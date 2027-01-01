// mesh-tls serves exactly two inherited local sockets. It never opens a network listener.
package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Provision fresh transport identities, separate from the radios and wallets.
// Only the peer certificate crosses the two station directories.
func provision(root string) error {
	for _, side := range []string{"a", "b"} {
		dir := filepath.Join(root, side)
		if err := os.Mkdir(dir, 0700); err != nil {
			return err
		}
	}
	for _, side := range []string{"a", "b"} {
		peer := "a"
		if side == "a" {
			peer = "b"
		}
		pub, priv, err := ed25519.GenerateKey(rand.Reader)
		if err != nil {
			return err
		}
		serial, err := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 126))
		if err != nil {
			return err
		}
		now := time.Now()
		name := side + ".barkmesh.invalid"
		template := &x509.Certificate{
			SerialNumber: serial, Subject: pkix.Name{CommonName: name}, DNSNames: []string{name},
			NotBefore: now.Add(-5 * time.Minute), NotAfter: now.AddDate(1, 0, 0),
			KeyUsage:    x509.KeyUsageDigitalSignature,
			ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth, x509.ExtKeyUsageServerAuth},
		}
		der, err := x509.CreateCertificate(rand.Reader, template, template, pub, priv)
		if err != nil {
			return err
		}
		key, err := x509.MarshalPKCS8PrivateKey(priv)
		if err != nil {
			return err
		}
		cert := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})
		for path, data := range map[string][]byte{
			side + "/identity.pem": pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: key}),
			side + "/cert.pem":     cert, peer + "/peer.pem": cert,
		} {
			if err := os.WriteFile(filepath.Join(root, path), data, 0600); err != nil {
				return err
			}
		}
	}
	return nil
}

func config(dir string) (*tls.Config, error) {
	protocols := []string{"barkmesh/2"}
	if os.Getenv("BARKMESH_PROTOCOL") == "3" {
		protocols = []string{"barkmesh/3", "barkmesh/2"}
		mailbox := os.Getenv("BARKMESH_MAILBOX_DELTA") == "1"
		compact := mailbox && os.Getenv("BARKMESH_MAILBOX_COMPACT") == "1"
		if mailbox {
			protocols = append([]string{"barkmesh/3m"}, protocols...)
		}
		if compact {
			protocols = append([]string{"barkmesh/3c"}, protocols...)
		}
		if os.Getenv("BARKMESH_PIGGYBACK") == "1" {
			protocols = append([]string{"barkmesh/3p"}, protocols...)
			if mailbox {
				protocols = append([]string{"barkmesh/3mp"}, protocols...)
			}
			if compact {
				protocols = append([]string{"barkmesh/3cp"}, protocols...)
			}
		}
		// A wide radio window is advertised only by helpers that can decode
		// its two-byte selective ACK. Older peers negotiate an ordinary v3 ALPN.
		if os.Getenv("BARKMESH_WIDE_WINDOW") == "1" {
			wide := make([]string, 0, len(protocols))
			for _, protocol := range protocols {
				if strings.HasPrefix(protocol, "barkmesh/3") {
					wide = append(wide, protocol+"w")
				}
			}
			protocols = append(wide, protocols...)
		}
		if os.Getenv("BARKMESH_SLIM_HEADER") == "1" {
			slim := make([]string, 0, len(protocols))
			for _, protocol := range protocols {
				// Slim headers cannot carry the original two 16-bit sequences.
				if strings.HasPrefix(protocol, "barkmesh/3") && !strings.HasSuffix(strings.TrimSuffix(protocol, "w"), "p") {
					slim = append(slim, protocol+"s")
				}
			}
			protocols = append(slim, protocols...)
		}
		// Offer session-long references only on matching preferred profiles.
		// Old peers still see their original ALPN and expiry rules.
		if compact && os.Getenv("BARKMESH_SESSION_PROOFS") == "1" {
			protocols = append([]string{protocols[0] + "r"}, protocols...)
			if os.Getenv("BARKMESH_PROOF_CACHE") == "1" {
				protocols = append([]string{protocols[0] + "d"}, protocols...)
			}
		}
		// One extra offer preserves every existing fallback, including the
		// proof-cache profile. Require explicit support from the local station.
		if os.Getenv("BARKMESH_SLIM_ACK") == "1" && os.Getenv("BARKMESH_SLIM_HEADER") == "1" && os.Getenv("BARKMESH_PIGGYBACK") == "1" {
			protocols = append([]string{protocols[0] + "a"}, protocols...)
		}
		// Only a matching preferred v3 profile can negotiate invoice packing.
		if os.Getenv("BARKMESH_LN_PACK") == "1" {
			protocols = append([]string{protocols[0] + "i"}, protocols...)
		}
	}
	identity, err := tls.LoadX509KeyPair(filepath.Join(dir, "cert.pem"), filepath.Join(dir, "identity.pem"))
	if err != nil {
		return nil, err
	}
	peer, err := os.ReadFile(filepath.Join(dir, "peer.pem"))
	if err != nil {
		return nil, err
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(peer) {
		return nil, errors.New("invalid peer certificate")
	}
	return &tls.Config{
		Certificates: []tls.Certificate{identity}, RootCAs: roots, ClientCAs: roots,
		ServerName: "b.barkmesh.invalid", ClientAuth: tls.RequireAndVerifyClientCert,
		MinVersion: tls.VersionTLS13, MaxVersion: tls.VersionTLS13,
		DynamicRecordSizingDisabled: true,
		CurvePreferences:            []tls.CurveID{tls.X25519MLKEM768},
		SessionTicketsDisabled:      true, NextProtos: protocols,
	}, nil
}

func run(side, dir string, wire, app net.Conn) error {
	cfg, err := config(dir)
	if err != nil {
		return err
	}
	var conn *tls.Conn
	switch side {
	case "a":
		conn = tls.Client(wire, cfg)
	case "b":
		conn = tls.Server(wire, cfg)
	default:
		return errors.New("invalid role")
	}
	if err := conn.SetDeadline(time.Now().Add(8 * time.Minute)); err != nil {
		return err
	}
	if err := conn.Handshake(); err != nil {
		return err
	}
	st := conn.ConnectionState()
	if st.CurveID != tls.X25519MLKEM768 || len(st.VerifiedChains) == 0 || st.Version != tls.VersionTLS13 {
		return errors.New("wrong TLS parameters")
	}
	// Local-only readiness byte. Old station software never offers extensions.
	negotiated := st.NegotiatedProtocol
	var features byte
	if negotiated != "barkmesh/2" && !strings.HasPrefix(negotiated, "barkmesh/3") {
		return errors.New("wrong relay protocol")
	}
	invoices := strings.HasSuffix(negotiated, "i")
	negotiated = strings.TrimSuffix(negotiated, "i")
	if strings.HasSuffix(negotiated, "a") {
		features |= 0x80
		negotiated = strings.TrimSuffix(negotiated, "a")
	}
	disk := strings.HasSuffix(negotiated, "rd")
	if disk {
		negotiated = strings.TrimSuffix(negotiated, "d")
	}
	if strings.HasSuffix(negotiated, "r") {
		features |= 0x04
		negotiated = strings.TrimSuffix(negotiated, "r")
	}
	if strings.HasSuffix(negotiated, "s") {
		features |= 0x08
		negotiated = strings.TrimSuffix(negotiated, "s")
	}
	if strings.HasSuffix(negotiated, "w") {
		features |= 0x10
		negotiated = strings.TrimSuffix(negotiated, "w")
	}
	base := map[string]byte{
		"barkmesh/2": 1, "barkmesh/3": 3, "barkmesh/3p": 0x83,
		"barkmesh/3m": 0x43, "barkmesh/3mp": 0xc3,
		"barkmesh/3c": 0x63, "barkmesh/3cp": 0xe3,
	}[negotiated]
	if base == 0 {
		return errors.New("wrong relay protocol")
	}
	ready := base | features
	// A client must wait for the server to verify the client certificate too.
	if side == "b" {
		if _, err = conn.Write([]byte{1}); err != nil {
			return err
		}
	} else {
		var reply [1]byte
		if _, err = io.ReadFull(conn, reply[:]); err != nil || reply[0] != 1 {
			return errors.New("no peer confirmation")
		}
	}
	if err := conn.SetDeadline(time.Time{}); err != nil {
		return err
	}
	fmt.Fprintln(os.Stderr, "paired", tls.VersionName(st.Version), st.CurveID, tls.CipherSuiteName(st.CipherSuite))
	// The zero prefix and pair identifier are local only. Rotating either
	// authenticated certificate starts a new cache namespace.
	header := []byte{ready}
	if disk {
		pair := sha256.New()
		pair.Write(cfg.Certificates[0].Certificate[0])
		pair.Write(st.PeerCertificates[0].Raw)
		header = pair.Sum([]byte{0, ready})
	}
	if invoices {
		// Local-only prefix. The optional disk cache header follows unchanged.
		header = append([]byte{2}, header...)
	}
	if _, err = app.Write(header); err != nil {
		return err
	}
	done := make(chan error, 2)
	go func() { _, err := io.Copy(conn, app); done <- err }()
	go func() { _, err := io.Copy(app, conn); done <- err }()
	return <-done
}

func inherited(arg string) net.Conn {
	n, err := strconv.Atoi(arg)
	if err != nil || n < 3 {
		os.Exit(2)
	}
	fd := os.NewFile(uintptr(n), "mesh")
	conn, err := net.FileConn(fd)
	fd.Close()
	if err != nil {
		os.Exit(2)
	}
	return conn
}

func main() {
	var err error
	switch {
	case len(os.Args) == 3 && os.Args[1] == "provision":
		err = provision(os.Args[2])
	case len(os.Args) == 5:
		err = run(os.Args[1], os.Args[2], inherited(os.Args[3]), inherited(os.Args[4]))
	default:
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "TLS operation failed:", err)
		os.Exit(1)
	}
}
