"""Dues calculation for the Jefferson Amateur Radio Club membership application.

Rules
-----
* Full year dues:  Full = $36, Associate = $36, Student = $18.
* Family members (same household): $18 each per full year, in addition to the
  primary member in one of the classes above.
* Renewals always pay the full-year amount, regardless of the date.
* New members pay a pro-rated amount:
      (full-year amount / 12) * number of remaining FULL months in the year.
  "Remaining full months" are the months after the current month, so an
  application dated July 15 is pro-rated for Aug-Dec = 5 months.
  The same pro-rating applies to family members.
* A $2.00 dues processing fee is added to every payment.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CLASS_DUES = {
    "Full": Decimal("36.00"),
    "Associate": Decimal("36.00"),
    "Student": Decimal("18.00"),
}
FAMILY_DUES = Decimal("18.00")
PROCESSING_FEE = Decimal("2.00")
MAX_FAMILY_MEMBERS = 10

CENT = Decimal("0.01")


def money(value: Decimal) -> str:
    return f"${value.quantize(CENT, ROUND_HALF_UP):,.2f}"


@dataclass
class LineItem:
    name: str            # short name (used as the PayPal item name)
    description: str     # human readable explanation of the charge
    quantity: int
    unit_amount: Decimal

    @property
    def total(self) -> Decimal:
        return (self.unit_amount * self.quantity).quantize(CENT, ROUND_HALF_UP)


@dataclass
class DuesQuote:
    application_type: str
    membership_class: str
    family_members: int
    as_of: date
    months: int                      # months being paid for (12 for renewals)
    items: list[LineItem] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((i.total for i in self.items), Decimal("0.00"))

    @property
    def description(self) -> str:
        """Plain-text description of what the member is paying for."""
        lines = [f"{i.description}: {money(i.total)}" for i in self.items]
        lines.append(f"Total due: {money(self.total)}")
        return "\n".join(lines)

    @property
    def short_description(self) -> str:
        """Fits in PayPal's 127 character purchase unit description."""
        fam = f" + {self.family_members} family" if self.family_members else ""
        period = (f"{self.as_of.year} full year" if self.months == 12
                  else f"{self.months} mo. of {self.as_of.year}")
        return (f"JARC {self.application_type} {self.membership_class} "
                f"membership{fam} ({period})")[:127]

    def to_dict(self) -> dict:
        return {
            "application_type": self.application_type,
            "membership_class": self.membership_class,
            "family_members": self.family_members,
            "as_of": self.as_of.isoformat(),
            "months": self.months,
            "items": [
                {"name": i.name, "description": i.description,
                 "quantity": i.quantity,
                 "unit_amount": f"{i.unit_amount:.2f}",
                 "total": f"{i.total:.2f}"}
                for i in self.items
            ],
            "total": f"{self.total:.2f}",
            "description": self.description,
            "short_description": self.short_description,
        }


class DuesError(ValueError):
    pass


def remaining_full_months(today: date) -> int:
    """Number of full calendar months left in the year after the current month."""
    return 12 - today.month


def month_span(today: date) -> str:
    months = remaining_full_months(today)
    if months == 0:
        return "no full months remaining"
    first = calendar.month_abbr[today.month + 1]
    return f"{first}-Dec" if months > 1 else "Dec"


def calculate_dues(application_type: str, membership_class: str,
                   family_members: int | str, today: date | None = None) -> DuesQuote:
    today = today or date.today()
    if application_type not in ("New", "Renewal"):
        raise DuesError("Select New Membership or Renewal Membership.")
    if membership_class not in CLASS_DUES:
        raise DuesError("Select a membership class (Full, Student or Associate).")
    try:
        family = int(family_members or 0)
    except (TypeError, ValueError):
        raise DuesError("Number of family members must be a whole number.")
    if family < 0 or family > MAX_FAMILY_MEMBERS:
        raise DuesError(f"Number of family members must be 0-{MAX_FAMILY_MEMBERS}.")

    year = today.year
    if application_type == "Renewal":
        months = 12
        factor = Decimal(1)
        period_txt = f"full year {year}"
    else:
        months = remaining_full_months(today)
        factor = Decimal(months) / Decimal(12)
        period_txt = (f"pro-rated {months}/12 for {month_span(today)} {year}"
                      if months else
                      f"pro-rated 0/12, no full months remaining in {year}")

    quote = DuesQuote(application_type, membership_class, family, today, months)

    class_full = CLASS_DUES[membership_class]
    class_amt = (class_full * factor).quantize(CENT, ROUND_HALF_UP)
    quote.items.append(LineItem(
        name=f"{membership_class} membership ({application_type})",
        description=(f"{application_type} {membership_class} membership, "
                     f"{period_txt} (full year {money(class_full)})"),
        quantity=1, unit_amount=class_amt))

    if family:
        fam_amt = (FAMILY_DUES * factor).quantize(CENT, ROUND_HALF_UP)
        quote.items.append(LineItem(
            name=f"Family member ({application_type})",
            description=(f"{family} family member{'s' if family != 1 else ''} "
                         f"in same household @ {money(fam_amt)} each, {period_txt} "
                         f"(full year {money(FAMILY_DUES)} each)"),
            quantity=family, unit_amount=fam_amt))

    quote.items.append(LineItem(
        name="Dues processing fee",
        description="Dues processing fee",
        quantity=1, unit_amount=PROCESSING_FEE))
    return quote
