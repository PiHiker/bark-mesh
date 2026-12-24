"use strict";

// Recognize only the destination. Bark still validates it during review.
// Never drop URI parameters, including a preferred Silent Payment address.
function qrDestination(raw,chain,expected) {
  if (typeof raw!=="string" || raw.length>2048 || !["signet","mainnet"].includes(chain)) return null;
  if (/^(?:(?:bitcoin:)?t?sp1|bitcoin:.*[?&](?:req-)?sp=)/i.test(raw))
    throw new Error("Silent Payments are not supported. Ask for a different payment method.");
  if (/^bitcoin:.*[?&](?:req-)?pay=/i.test(raw))
    throw new Error("Private payment links are not supported. Ask for a different payment method.");
  const [,scheme="",value=""]= /^(?:(ark|bitcoin|lightning):)?([a-z0-9]+)$/i.exec(raw)||[];
  if (!value || (value!==value.toLowerCase() && value!==value.toUpperCase())) return null;
  const text=value.toLowerCase(), main=chain==="mainnet";
  const formats=[
    ["ark","Ark address",main?"ark1":"tark1",/^[023456789acdefghjklmnpqrstuvwxyz]{30,220}$/],
    ["lightning","Lightning invoice",main?"lnbc":"lntbs",/^[1-9][0-9]{0,12}[munp]?1[023456789acdefghjklmnpqrstuvwxyz]{117,}$/],
    ["bitcoin","Bitcoin address","tb1",/^(?:q[023456789acdefghjklmnpqrstuvwxyz]{38}|p[023456789acdefghjklmnpqrstuvwxyz]{58})$/]
  ];
  for (const [kind,label,prefix,tail] of formats) {
    if ((expected && kind!==expected) || (scheme && scheme.toLowerCase()!==kind)) continue;
    if ((main && kind==="bitcoin") || text.length>1200) continue;
    if (text.startsWith(prefix) && tail.test(text.slice(prefix.length))) return {kind,label,text};
  }
  return null;
}

async function localQRReader() {
  if (window.BarcodeDetector) {
    try {
      if ((await BarcodeDetector.getSupportedFormats()).includes("qr_code")) {
        const native=new BarcodeDetector({formats:["qr_code"]});
        return async canvas=>(await native.detect(canvas)).map(code=>code.rawValue);
      }
    } catch { /* Use the local decoder when the browser cannot initialize its own. */ }
  }
  const {default:read}=await import("/decoder.js");
  return canvas=>{
    const {width,height}=canvas, ctx=canvas.getContext("2d",{willReadFrequently:true});
    const decode=()=>read(ctx.getImageData(0,0,width,height).data,width,height);
    const first=decode();
    if (!first) return [];
    // jsQR returns one result. Mask it and check for another before accepting.
    const p=first.location;
    ctx.fillStyle="white";
    ctx.beginPath();
    for (const point of [p.topLeftCorner,p.topRightCorner,p.bottomRightCorner,p.bottomLeftCorner])
      ctx.lineTo(point.x,point.y);
    ctx.fill();
    return decode() ? [first.data,null] : [first.data];
  };
}

function scanQR(chain,expected,active,accept) {
  const dialog=document.createElement("dialog");
  dialog.className="qrScan";
  dialog.setAttribute("aria-labelledby","scanTitle");
  dialog.innerHTML=`
    <button class="dismiss" type="button" aria-label="Close scanner">×</button>
    <h2 id="scanTitle">Scan QR</h2>
    <p class="hint"></p>
    <video muted playsinline hidden></video>
    <textarea aria-label="Scanned destination" readonly spellcheck="false" rows="5" hidden></textarea>
    <p role="status"></p>
    <div><button type="button" class="camera">Use camera</button>
      <button type="button" class="photo">Choose image</button></div>
    <input type="file" accept="image/png,image/jpeg,image/webp" hidden>
    <button type="button" class="use" hidden></button>
    <small>Processed on this device. Nothing is sent.</small>`;
  document.body.append(dialog);
  const el=s=>dialog.querySelector(s);
  const camera=el(".camera"), video=el("video"), file=el("input"), result=el("textarea");
  const status=el("[role=status]"), use=el(".use"), canvas=document.createElement("canvas");
  video.muted=true;
  const network=chain==="mainnet"?"Mainnet":"Signet";
  const label={ark:"Ark address",bitcoin:"Bitcoin address",lightning:"BOLT11 invoice"}[expected];
  el(".hint").textContent=network+" · "+(label || "Read only");
  let stream, timer, timeout, serial=0, reader, picking=false;
  const stop=()=>{
    ++serial;
    clearTimeout(timer);
    clearTimeout(timeout);
    stream?.getTracks().forEach(track=>track.stop());
    stream=null;
    video.srcObject=null;
    video.hidden=true;
    camera.disabled=false;
    canvas.width=canvas.height=0;
  };
  const close=()=>{
    stop();
    document.removeEventListener("visibilitychange",hidden);
    window.removeEventListener("pagehide",close);
    clearInterval(guard);
    result.value=file.value="";
    dialog.close();
    dialog.remove();
  };
  // A phone can background this tab while its photo picker is open.
  const hidden=()=>{if (document.hidden && !picking) close();};
  const guard=setInterval(()=>{if (!dialog.open || !active()) close();},300);
  document.addEventListener("visibilitychange",hidden);
  window.addEventListener("pagehide",close);
  el(".dismiss").onclick=close;
  dialog.oncancel=e=>{e.preventDefault();close();};
  const valid=id=>id===serial && dialog.open && !document.hidden && active();
  const fail=message=>{stop();status.textContent=message;};
  const inspect=async(source,width,height,id)=>{
    reader??=localQRReader();
    const decode=await reader;
    if (!valid(id)) return;
    const scale=Math.min(1,1280/Math.max(width,height));
    canvas.width=Math.round(width*scale);
    canvas.height=Math.round(height*scale);
    canvas.getContext("2d",{willReadFrequently:true}).drawImage(source,0,0,canvas.width,canvas.height);
    const codes=await decode(canvas);
    if (!valid(id) || !codes.length) return;
    if (codes.length!==1) return fail("More than one code detected. Show one code at a time.");
    let found;
    try {found=qrDestination(codes[0],chain,expected);}
    catch(error) {return fail(error.message);}
    if (!found) return fail("Use a single address or invoice for this network and payment type, without extra parameters.");
    stop();
    el("div").hidden=true;
    result.value=found.text;
    result.hidden=use.hidden=false;
    status.textContent=found.label+" · Check the full text before continuing.";
    use.textContent=accept?"Use "+(found.kind==="lightning"?"invoice":"address"):"Copy text";
    use.onclick=async()=>{
      if (!active() || document.hidden) return close();
      if (accept) {
        const value=result.value;
        close();
        accept(value);
      } else {
        result.select();
        try {await navigator.clipboard.writeText(result.value);status.textContent="Copied.";}
        catch {status.textContent="Copy the selected text manually.";}
      }
    };
    use.focus();
  };
  function choose(capture) {
    stop();
    picking=true;
    if (capture) file.setAttribute("capture","environment");
    else file.removeAttribute("capture");
    status.textContent="Choose a PNG, JPEG or WebP up to 8 MB.";
    file.click();
  }
  el(".photo").onclick=()=>choose(false);
  file.oncancel=()=>{picking=false;};
  if (!navigator.mediaDevices?.getUserMedia || !window.isSecureContext) {
    camera.hidden=!("capture" in file);
    camera.textContent="Take photo";
    camera.onclick=()=>choose(true);
    status.textContent="Live camera needs HTTPS or localhost. Choose a photo or screenshot.";
  } else camera.onclick=async()=>{
    stop();
    const id=serial;
    camera.disabled=true;
    status.textContent="Allow camera access, then center one QR code.";
    timeout=setTimeout(()=>fail("Camera stopped after one minute. Try again or choose an image."),60000);
    try {
      const media=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:"environment"},width:{ideal:1280}}});
      if (!valid(id)) return media.getTracks().forEach(track=>track.stop());
      stream=media;
      video.srcObject=stream;
      video.hidden=false;
      await video.play();
      const tick=async()=>{
        if (!valid(id)) return;
        try {
          if (video.readyState>=2) await inspect(video,video.videoWidth,video.videoHeight,id);
          if (valid(id)) timer=setTimeout(tick,240);
        } catch {if (valid(id)) fail("Camera scan failed. Try a clear image instead.");}
      };
      tick();
    } catch {if (valid(id)) fail("Camera unavailable. Allow access or choose an image.");}
  };
  file.onchange=async()=>{
    picking=false;
    const image=file.files[0], id=serial;
    file.value="";
    if (!image || !valid(id)) return;
    if (image.size>8000000 || !file.accept.split(",").includes(image.type)) return fail("Choose a PNG, JPEG or WebP up to 8 MB.");
    let bitmap;
    try {
      status.textContent="Reading image…";
      bitmap=await createImageBitmap(image);
      await inspect(bitmap,bitmap.width,bitmap.height,id);
      if (valid(id)) fail("No QR code found. Try a sharper, closer image.");
    } catch {if (valid(id)) fail("Could not read this image. Try another file.");}
    finally {bitmap?.close();}
  };
  dialog.showModal();
}

// The monitor has no editable fields and no payment actions.
const qrMonitor=document.getElementById("scanMonitor");
if (qrMonitor) qrMonitor.onclick=()=>{
  const chain=document.body.dataset.chain;
  if (chain) scanQR(chain,null,()=>chain===document.body.dataset.chain);
};
