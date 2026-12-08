"""
Management command to recover BBC subscription records lost during the
Dec 7-8 2026 deployment outage (disk full / missing columns).

Usage:
    python manage.py recover_bbc_subscriptions --log-file /path/to/server.log --dry-run
    python manage.py recover_bbc_subscriptions --log-file /path/to/server.log
"""

import ast
import re
from datetime import datetime, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Subscription, Transaction, User

BBC_PLAN_MAP = {
    # Math Solve
    "23410220000051582": {"game": "Math Solve",    "game_slug": "mathsolve", "plan": "daily",   "amount": 100},
    "23410220000051583": {"game": "Math Solve",    "game_slug": "mathsolve", "plan": "weekly",  "amount": 200},
    "23410220000051584": {"game": "Math Solve",    "game_slug": "mathsolve", "plan": "monthly", "amount": 500},
    # NaijaIQ
    "23410220000051589": {"game": "NAIJAIQ",       "game_slug": "naijaiq",   "plan": "daily",   "amount": 100},
    "23410220000051590": {"game": "NAIJAIQ",       "game_slug": "naijaiq",   "plan": "weekly",  "amount": 200},
    "23410220000051591": {"game": "NAIJAIQ",       "game_slug": "naijaiq",   "plan": "monthly", "amount": 500},
    # SkillUp Naija
    "23410220000051598": {"game": "SkillUp Naija", "game_slug": "skillup",   "plan": "daily",   "amount": 100},
    "23410220000051599": {"game": "SkillUp Naija", "game_slug": "skillup",   "plan": "weekly",  "amount": 200},
    "23410220000051600": {"game": "SkillUp Naija", "game_slug": "skillup",   "plan": "monthly", "amount": 500},
    # GoalFest
    "23410220000051627": {"game": "GOALFEST",      "game_slug": "goalfest",  "plan": "daily",   "amount": 100},
    "23410220000051628": {"game": "GOALFEST",      "game_slug": "goalfest",  "plan": "weekly",  "amount": 200},
    "23410220000051629": {"game": "GOALFEST",      "game_slug": "goalfest",  "plan": "monthly", "amount": 500},
}

FALLBACK_DURATION_MAP = {
    "daily":   {"18": 75, "12": 50, "6": 30},
    "weekly":  {"96": 150, "24": 100, "18": 75, "12": 50, "6": 30},
    "monthly": {"240": 250, "168": 200, "96": 150, "24": 100, "18": 75, "12": 50, "6": 30},
}

UNSUBSCRIBE_OPS = {"ACI", "SCI", "GCI", "ACO", "SCO", "GCO", "ACU", "SCU", "GCU"}

LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*BBC FULL PAYLOAD:\s*(\{.+\})\s*$"
)


class Command(BaseCommand):
    help = (
        "Recover BBC subscription records from PythonAnywhere server log lines "
        "that were never saved during the Dec 7-8 2026 outage."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--log-file",
            required=True,
            metavar="PATH",
            help="Path to the server log file containing BBC FULL PAYLOAD lines.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            default=False,
            help="Parse and report what would be inserted without writing to the database.",
        )

    def handle(self, *args, **options):
        log_file = options["log_file"]
        dry_run = options["dry_run"]

        counters = {
            "parsed": 0,
            "bad_result": 0,
            "unsubscribe_op": 0,
            "unknown_plan": 0,
            "user_not_found": 0,
            "already_exists": 0,
            "inserted": 0,
        }

        try:
            with open(log_file, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        except OSError as exc:
            self.stderr.write(self.style.ERROR(f"Cannot open log file: {exc}"))
            return

        # --- Preload all lookups into memory for speed ---
        self.stdout.write("Preloading users...")
        user_map = {}
        for u in User.objects.select_related("current_game").iterator():
            if u.phone and u.current_game:
                key = (u.phone, u.current_game.name.upper())
                user_map[key] = u
        self.stdout.write(f"Loaded {len(user_map)} user-game pairs.")

        self.stdout.write("Preloading existing sequence numbers...")
        existing_seqs = set()
        for txn in Transaction.objects.filter(metadata__has_key="bbc_sequence_no").iterator():
            seq = txn.metadata.get("bbc_sequence_no")
            if seq:
                existing_seqs.add(str(seq))
        self.stdout.write(f"Loaded {len(existing_seqs)} existing sequence numbers.")

        self.stdout.write("Preloading existing subscriptions...")
        existing_subs = set()
        for sub in Subscription.objects.values("user_id", "created_at", "amount").iterator():
            existing_subs.add((sub["user_id"], sub["created_at"].date(), sub["amount"]))
        self.stdout.write(f"Loaded {len(existing_subs)} existing subscriptions.")

        self.stdout.write("Processing log lines...")

        for line in lines:
            match = LINE_RE.match(line.strip())
            if not match:
                continue

            counters["parsed"] += 1
            ts_str, dict_str = match.group(1), match.group(2)

            try:
                payload = ast.literal_eval(dict_str)
            except (ValueError, SyntaxError) as exc:
                self.stderr.write(f"  Could not parse payload: {exc}")
                counters["bad_result"] += 1
                continue

            # 1. Skip failed charges
            if payload.get("resultCode") != "0" or payload.get("result") != "Success":
                counters["bad_result"] += 1
                continue

            # 2. Skip unsubscription operations
            operation_id = payload.get("operationId", "")
            if operation_id in UNSUBSCRIBE_OPS:
                counters["unsubscribe_op"] += 1
                continue

            # 3. Resolve plan — handle _R_F_<N>_H fallback suffix
            applied_plan_raw = payload.get("appliedPlan", "")
            fallback_match = re.search(r"_R_F_(\d+)_H$", applied_plan_raw)
            is_fallback = bool(fallback_match)
            fallback_hours = fallback_match.group(1) if is_fallback else None
            applied_plan = applied_plan_raw[:fallback_match.start()] if is_fallback else applied_plan_raw

            plan_info = BBC_PLAN_MAP.get(applied_plan)
            if plan_info is None:
                counters["unknown_plan"] += 1
                continue

            game_name = plan_info["game"]
            plan_type = plan_info["plan"]

            # 4. Calculate amount
            charge_amount = int(float(payload.get("chargeAmount", "0")))
            validity_days_str = payload.get("validityDays", "1")

            if is_fallback:
                fallback_amounts = FALLBACK_DURATION_MAP.get(plan_type, {})
                amount = fallback_amounts.get(fallback_hours, fallback_amounts.get(validity_days_str, charge_amount))
            else:
                amount = charge_amount

            if amount == 0:
                counters["unsubscribe_op"] += 1
                continue

            # 5. Normalize phone
            calling_party = payload.get("callingParty", "")
            normalized_phone = "0" + calling_party[3:] if calling_party.startswith("234") else calling_party

            # 6. Look up user from preloaded map
            user = user_map.get((normalized_phone, game_name.upper()))
            if user is None:
                counters["user_not_found"] += 1
                continue

            # 7. Parse timestamp
            log_timestamp_naive = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            log_timestamp = timezone.make_aware(log_timestamp_naive)
            sequence_no = payload.get("sequenceNo", "")

            # 8. Idempotency checks (in-memory)
            if str(sequence_no) in existing_seqs:
                counters["already_exists"] += 1
                continue

            if (user.pk, log_timestamp.date(), amount) in existing_subs:
                counters["already_exists"] += 1
                continue

            # 9. Calculate expires_at
            validity_type = payload.get("validityType", "DD")
            try:
                validity_value = int(validity_days_str)
            except ValueError:
                validity_value = 1

            expires_at = (
                log_timestamp + timedelta(hours=validity_value)
                if validity_type == "HH"
                else log_timestamp + timedelta(days=validity_value)
            )

            # 10. Wallet points
            rp_added = {100: 100, 200: 200, 500: 500}.get(amount, amount)

            if dry_run:
                self.stdout.write(
                    f"  [DRY-RUN] Would insert: user={user.username!r}, "
                    f"game={game_name!r}, plan={plan_type!r}, amount={amount}, "
                    f"rp={rp_added}, ts={log_timestamp}, seq={sequence_no!r}"
                )
                counters["inserted"] += 1
                existing_seqs.add(str(sequence_no))
                existing_subs.add((user.pk, log_timestamp.date(), amount))
                continue

            # 11. Create Subscription
            sub = Subscription.objects.create(
                user=user,
                plan_type=plan_type,
                amount=amount,
                is_active=True,
                is_cancelled=False,
                expires_at=expires_at,
                operation_id=operation_id,
                bearer_id=payload.get("bearerId"),
                ren_flag=payload.get("renFlag"),
                channel="BBC",
            )
            Subscription.objects.filter(pk=sub.pk).update(created_at=log_timestamp)

            # 12. Create Transaction
            txn = Transaction.objects.create(
                user=user,
                game=game_name,
                difficulty=f"BBC MTN Top-up ({plan_type.title()}) [RECOVERED]",
                amount=amount,
                score=rp_added,
                metadata={"bbc_sequence_no": sequence_no, "recovered": True},
            )
            Transaction.objects.filter(pk=txn.pk).update(created_at=log_timestamp)

            # 13. Wallet update
            user.wallet_points = (user.wallet_points or 0) + rp_added
            user.save(update_fields=["wallet_points"])

            existing_seqs.add(str(sequence_no))
            existing_subs.add((user.pk, log_timestamp.date(), amount))
            counters["inserted"] += 1

        self.stdout.write("\n=== BBC Subscription Recovery Summary ===")
        self.stdout.write(f"Total parsed:              {counters['parsed']}")
        self.stdout.write(f"Skipped (bad result):      {counters['bad_result']}")
        self.stdout.write(f"Skipped (unsubscribe op):  {counters['unsubscribe_op']}")
        self.stdout.write(f"Skipped (unknown plan):    {counters['unknown_plan']}")
        self.stdout.write(f"Skipped (user not found):  {counters['user_not_found']}")
        self.stdout.write(f"Skipped (already exists):  {counters['already_exists']}")
        self.stdout.write(f"{'Would insert' if dry_run else 'Inserted'}:                  {counters['inserted']}")
        self.stdout.write(f"Dry run mode:              {dry_run}")
