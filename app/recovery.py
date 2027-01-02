"""Single-writer recovery for the isolated station."""

# Initial delay after the last state change, then gaps between attempts.
SCHEDULE = {"resume": (45, 120, 300), "mailbox": (180, 300, 900), "review": (45,)}


class Recovery:
    def __init__(self, engine, publish=lambda: None):
        self.e, self.publish = engine, publish
        self.next_check = 0
        self.next_watch = 0
        self.e.db.execute("""CREATE TABLE IF NOT EXISTS recovery (
            id TEXT, operation TEXT, attempts INTEGER NOT NULL, due INTEGER NOT NULL,
            PRIMARY KEY(id,operation))""")

    def eligible(self, p, operation):
        e = self.e
        schedule = SCHEDULE[operation]
        if e.now() < p["updated"] + schedule[0]:
            return False
        previous = e.db.execute("SELECT * FROM recovery WHERE id=? AND operation=?",
                                (p["id"], operation)).fetchone()
        n = previous["attempts"] if previous else 0
        if n >= len(schedule) or (previous and previous["due"] > e.now()):
            return False
        return n + 1

    def reserve(self, p, operation):
        """Persist the next permitted time before doing any external work."""
        attempt = self.eligible(p, operation)
        if attempt:
            schedule = SCHEDULE[operation]
            due = self.e.now() + schedule[attempt] if attempt < len(schedule) else 0
            self.e.db.execute("INSERT OR REPLACE INTO recovery VALUES (?,?,?,?)",
                              (p["id"], operation, attempt, due))
        return attempt

    def check(self, ids, operation):
        e = self.e
        e.recovering.update(ids)
        try:
            self.publish()
            try:
                operation()
            finally:
                # A timeout may mean only the response was lost.
                e.check_history()
        finally:
            e.recovering.clear()
            self.next_check = e.now() + 30
            self.publish()

    def mailbox_watch(self):
        watch = getattr(getattr(self.e.radio, "current", None), "mailwatch", None)
        inbox = getattr(self.e, "inbox", None)
        if inbox and inbox.mode == "scheduled":
            return None
        if watch is not None and inbox:
            watch.persistent = inbox.mode == "persistent"
        return watch

    def sync_for_lightning(self):
        if not self.read_ready_mailbox():
            self.e.sync_mailbox()

    def wait_for_mailbox(self, timeout):
        watch = self.mailbox_watch()
        if watch is not None and (watch.persistent is True or self.e.external_waiting() is not None):
            return watch.wait_active(timeout)
        return False

    def read_ready_mailbox(self):
        # Only share alerts already queued before this read. A notice arriving
        # during the RPC may refer to a newer checkpoint and needs its own read.
        watch = self.mailbox_watch()
        if (watch is not None and watch.status() == "ready"
                and (watch.persistent is True or self.e.external_waiting() is not None)
                and watch.take() == "sync"):
            return self.read_watch(watch, "sync")
        return False

    def read_watch(self, watch, action):
        e = self.e
        persistent = watch.persistent is True
        # Bound automatic reads across failures and radio reconnects.
        # A wakeup needs a fresh checkpoint before subscribing again.
        delay = 30
        try:
            if action == "sync":
                e.record("Mailbox activity detected, checking for credit")
            before = e.wallet.credit_snapshot() if action == "sync" else None
            e.sync_mailbox()
            if before is not None:
                after = e.wallet.credit_snapshot()
                if after and after-before:
                    watch.confirmed()
            if persistent and (action == "sync" or watch.status() == "idle"):
                delay = 5
            return True
        finally:
            self.next_watch = e.now()+delay
            watch.finish_open()

    def run(self):
        e = self.e
        if not e.radio.ready():
            return False
        watch = self.mailbox_watch()
        if watch is not None:
            persistent = watch.persistent is True
            if persistent and e.now() >= self.next_watch and watch.status() == "idle":
                watch.request()
            action = watch.take()
            if action in ("open","sync") and (persistent or e.external_waiting() is not None):
                return self.read_watch(watch, action)
        if e.now() < self.next_check:
            return False
        self.next_check = e.now() + 30
        rows = e.unresolved()
        changed = False
        for p in rows:
            e.reconcile(p)
            if e.get(p["id"])["state"] != p["state"]:
                changed = True
        if changed:
            return True
        # Only A needs assistance. B already has Bark's automatic daemon sync.
        outgoing = [p for p in rows if p["role"] == "pay"]
        for p in outgoing:
            if not self.eligible(p, "resume"):
                continue
            match = e.wallet.pending_send(p) if len(outgoing) == 1 else None
            if type(match) is not int or not e.can_bind_peer(p, match):
                if self.reserve(p, "review"):
                    e.record("Recovery waiting for exact match", p["id"])
                continue
            attempt = self.reserve(p, "resume")
            if not attempt:
                continue
            e.change(p["id"], "submitted", movement=match)
            e.record("Resuming pending send", p["id"])
            try:
                self.check([p["id"]], lambda: e.wallet.resume(e.get(p["id"])))
            finally:
                if e.get(p["id"])["state"] == "submitted":
                    if attempt == len(SCHEDULE["resume"]):
                        e.change(p["id"], "uncertain")
                        e.record("Recovery paused for review", p["id"])
                    else:
                        e.record("Awaiting confirmed debit", p["id"])
            return True
        # A notice can be lost before the receiving station learns about a
        # payment. One mailbox check covers every waiting address.
        due = [p for p in rows if p["role"] == "receive" and
               self.reserve(p, "mailbox")]
        if due:
            e.record("Checking for missing receipt", due[0]["id"])
            self.check([p["id"] for p in due], e.sync_mailbox)
            return True
        if e.inbox_due() and (watch is None or watch.status() != 'active'):
            e.sync_mailbox()
            return True
        return False
