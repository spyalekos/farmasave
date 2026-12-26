from datetime import date, datetime, timedelta
import database

WEEKDAY_NAMES_SHORT = ["Δευ", "Τρί", "Τετ", "Πέμ", "Παρ", "Σάβ", "Κυρ"]
TIME_SLOTS_ORDER = ["Πρωί", "Μεσημέρι", "Απόγευμα", "Βράδυ", "Πριν τον ύπνο"]
MEAL_ORDER = {
    "Με άδειο στομάχι": 0,
    "Πριν το φαγητό": 1,
    "Οποτεδήποτε": 2,
    "Μετά το φαγητό": 3,
}


def format_qty(value: float) -> str:
    """Format tablet/dose quantity nicely, supporting half doses (0.5 -> ½, 1.5 -> 1½)."""
    val = round(float(value or 0), 2)
    if abs(val - 0.5) < 1e-6:
        return "½"
    whole = int(val)
    frac = round(val - whole, 2)
    if abs(frac) < 1e-6:
        return str(whole)
    if abs(frac - 0.5) < 1e-6:
        return f"{whole}½" if whole > 0 else "½"
    return f"{val:g}"


def format_frequency_label(frequency_type: str, frequency_value: str) -> str:
    if frequency_type == "every_n_days":
        try:
            n = max(1, int(frequency_value or 1))
        except ValueError:
            n = 1
        if n == 1:
            return "Καθημερινά"
        if n == 2:
            return "Μέρα παρά μέρα"
        return f"Κάθε {n} ημέρες"
    if frequency_type == "weekdays":
        indices = []
        for x in (frequency_value or "").split(","):
            x = x.strip()
            if x.isdigit() and 0 <= int(x) <= 6:
                indices.append(int(x))
        if not indices:
            return "Καμία ημέρα"
        return ", ".join(WEEKDAY_NAMES_SHORT[i] for i in sorted(set(indices)))
    return "Καθημερινά"


def is_scheduled_on_date(
    target_date: date,
    inv_date: date,
    frequency_type: str,
    frequency_value: str,
) -> bool:
    """Return True if a medication is scheduled to be taken on target_date."""
    if frequency_type == "every_n_days":
        try:
            n = max(1, int(frequency_value or 1))
        except ValueError:
            n = 1
        delta = (target_date - inv_date).days
        return delta % n == 0
    if frequency_type == "weekdays":
        allowed = {
            int(x.strip())
            for x in (frequency_value or "").split(",")
            if x.strip().isdigit()
        }
        return target_date.weekday() in allowed
    return True


def _parse_med_record(med_row) -> dict:
    """Normalize a row from database.get_all_medications() into a dict."""
    (
        med_id,
        name,
        typ,
        ppb,
        boxes,
        pieces,
        dosage_per_day,
        inv_date_str,
        dose_amount,
        schedule_times,
        frequency_type,
        frequency_value,
        meal_relation,
    ) = med_row

    times_list = [t.strip() for t in (schedule_times or "").split(",") if t.strip()]
    if not times_list:
        times_list = ["Πρωί"]

    dose_amt = float(dose_amount if dose_amount is not None else (dosage_per_day or 0))
    daily_eq = float(dosage_per_day or 0)
    per_day_when_taken = dose_amt * len(times_list)

    initial_total = float(pieces or 0) + (int(boxes or 0) * int(ppb or 0))
    if inv_date_str:
        inv_date = datetime.strptime(inv_date_str, "%Y-%m-%d").date()
    else:
        inv_date = datetime.now().date()

    return {
        "id": med_id,
        "name": name,
        "type": typ,
        "ppb": int(ppb or 0),
        "boxes": int(boxes or 0),
        "pieces": float(pieces or 0),
        "initial_total": initial_total,
        "inv_date": inv_date,
        "inv_date_str": inv_date_str or "-",
        "dose_amount": dose_amt,
        "daily_equivalent": daily_eq,
        "per_day_when_taken": per_day_when_taken,
        "schedule_times": times_list,
        "frequency_type": frequency_type or "daily",
        "frequency_value": str(frequency_value or "1"),
        "meal_relation": meal_relation or "Οποτεδήποτε",
    }


def compute_current_stock(med_info: dict, on_date: date | None = None) -> float:
    """Simulate exact stock remaining at the start of `on_date`."""
    if on_date is None:
        on_date = datetime.now().date()
    inv_date = med_info["inv_date"]
    stock = med_info["initial_total"]
    if on_date <= inv_date or med_info["per_day_when_taken"] <= 0:
        return max(0.0, round(stock, 2))

    days_passed = (on_date - inv_date).days
    # Fast path for daily
    if med_info["frequency_type"] == "daily":
        consumed = days_passed * med_info["per_day_when_taken"]
        return max(0.0, round(stock - consumed, 2))

    # Exact day-by-day for every_n_days / weekdays (cap at 3650 days safety)
    for d_offset in range(min(days_passed, 3650)):
        d = inv_date + timedelta(days=d_offset)
        if is_scheduled_on_date(d, inv_date, med_info["frequency_type"], med_info["frequency_value"]):
            stock -= med_info["per_day_when_taken"]
            if stock <= 0:
                return 0.0
    return max(0.0, round(stock, 2))


def get_depletion_info():
    """Return (earliest_tuple, sorted_list) where each item is
    (name, depletion_date, days_left, current_total, med_info).
    """
    meds = database.get_all_medications()
    depletion_list = []
    today = datetime.now().date()

    for med in meds:
        info = _parse_med_record(med)
        per_taken = info["per_day_when_taken"]
        if per_taken <= 0:
            continue

        current_total = compute_current_stock(info, today)
        if current_total <= 0:
            depletion_list.append((info["name"], today, 0.0, 0.0, info))
            continue

        # Simulate forward up to 1825 days (5 years) to find exact depletion date
        if info["frequency_type"] == "daily":
            days_left = current_total / per_taken
            depletion_date = today + timedelta(days=int(days_left))
            depletion_list.append((info["name"], depletion_date, days_left, current_total, info))
        else:
            sim_stock = current_total
            depletion_date = today + timedelta(days=1825)
            days_left = 1825.0
            for offset in range(1825):
                d = today + timedelta(days=offset)
                if is_scheduled_on_date(d, info["inv_date"], info["frequency_type"], info["frequency_value"]):
                    sim_stock -= per_taken
                    if sim_stock <= 1e-6:
                        depletion_date = d
                        days_left = float(offset + 1)
                        break
            depletion_list.append((info["name"], depletion_date, days_left, current_total, info))

    if depletion_list:
        depletion_list.sort(key=lambda x: x[1])
        return depletion_list[0], depletion_list
    return None, []


def generate_schedule(days_ahead: int = 30):
    """Return list of (date, list_of_intake_dicts) for the next `days_ahead` days."""
    meds = database.get_all_medications()
    start_date = datetime.now().date()
    med_states = []
    for med in meds:
        info = _parse_med_record(med)
        stock = compute_current_stock(info, start_date)
        med_states.append({"info": info, "stock": stock})

    schedule = []
    for i in range(days_ahead):
        d = start_date + timedelta(days=i)
        day_entries = []
        for state in med_states:
            info = state["info"]
            if info["per_day_when_taken"] <= 0 or state["stock"] <= 1e-6:
                continue
            if is_scheduled_on_date(d, info["inv_date"], info["frequency_type"], info["frequency_value"]):
                will_run_out = (state["stock"] - info["per_day_when_taken"]) <= 1e-6
                day_entries.append(
                    {
                        "name": info["name"],
                        "type": info["type"],
                        "dose_amount": info["dose_amount"],
                        "times": info["schedule_times"],
                        "meal_relation": info["meal_relation"],
                        "runs_out_today": will_run_out,
                    }
                )
                state["stock"] = max(0.0, state["stock"] - info["per_day_when_taken"])
        if day_entries:
            schedule.append((d, day_entries))
    return schedule


def generate_month_calendar_data(year: int, month: int) -> dict[date, list[dict]]:
    """Return a mapping {date: [entry_dict, ...]} for every day in (year, month)."""
    meds = database.get_all_medications()
    today = datetime.now().date()
    month_start = date(year, month, 1)
    if month == 12:
        next_month_start = date(year + 1, 1, 1)
    else:
        next_month_start = date(year, month + 1, 1)
    days_in_month = (next_month_start - month_start).days

    sim_start = min(today, month_start)
    med_states = []
    for med in meds:
        info = _parse_med_record(med)
        stock = compute_current_stock(info, sim_start)
        med_states.append({"info": info, "stock": stock})

    result: dict[date, list[dict]] = {
        month_start + timedelta(days=i): [] for i in range(days_in_month)
    }

    total_days = (next_month_start - sim_start).days
    for offset in range(max(0, total_days)):
        d = sim_start + timedelta(days=offset)
        for state in med_states:
            info = state["info"]
            if d < info["inv_date"]:
                continue
            if info["per_day_when_taken"] <= 0 or state["stock"] <= 1e-6:
                continue
            if is_scheduled_on_date(d, info["inv_date"], info["frequency_type"], info["frequency_value"]):
                will_run_out = (state["stock"] - info["per_day_when_taken"]) <= 1e-6
                if month_start <= d < next_month_start:
                    result[d].append(
                        {
                            "id": info["id"],
                            "name": info["name"],
                            "type": info["type"],
                            "dose_amount": info["dose_amount"],
                            "times": info["schedule_times"],
                            "meal_relation": info["meal_relation"],
                            "runs_out_today": will_run_out,
                            "remaining_after": max(0.0, round(state["stock"] - info["per_day_when_taken"], 2)),
                        }
                    )
                state["stock"] = max(0.0, state["stock"] - info["per_day_when_taken"])

    return result
