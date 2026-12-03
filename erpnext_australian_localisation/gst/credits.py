"""Chronological invoice/credit attribution without changing earlier periods."""

from dataclasses import replace
from decimal import Decimal

from .models import Detail
from .money import day, decimal, money


class CreditCalculator:
	def __init__(self, calculator, source, credits):
		self.calculator, self.source, self.credits = calculator, source, credits
		self.profile = profile(source.components)
		self.attributed = {
			key: money(value.amount) for key, value in profile(source.prior_attributed).items()
		}
		self.paid = decimal(source.prior_settled)
		self.gross = decimal(source.gross)
		self.covered = all(
			self.attributed.get(key, 0) == money(row.amount) for key, row in self.profile.items()
		)
		self.pending = {}
		if (
			source.opening
			and source.doctype == "Purchase Invoice"
			and calculator.basis(day(source.baseline_date or source.date)) == "Non-cash"
		):
			if any(
				key[0] == "1B" and self.attributed.get(key, 0) != money(row.amount)
				for key, row in self.profile.items()
			):
				calculator.issue(
					"unclaimed_purchase_credit_allocation",
					"A credit against an opening purchase with unclaimed GST needs a reviewed period result for its invoice group.",
					source,
				)

	def run(self):
		if self.gross <= 0 or any(decimal(credit.gross) >= 0 for credit in self.credits):
			self.calculator.issue(
				"credit_direction",
				"Linked credits require a positive original and negative credit amounts.",
				self.source,
			)
			return
		for when, _priority, _identity, kind, source, settlement in self.events():
			if when > self.calculator.end:
				continue
			basis = self.calculator.basis(when)
			if not basis:
				self.calculator.issue(
					"missing_source_basis", "A linked source event predates the GST basis history.", source
				)
				continue
			if kind == "credit":
				self.credit(when, source, basis)
			elif kind == "refund":
				self.refund(when, source, settlement)
			else:
				if kind == "payment":
					self.paid += decimal(settlement.amount)
					if self.paid > self.gross + self.refund_remaining():
						self.calculator.issue(
							"overallocated_source",
							"Payments exceed the remaining invoice and refund balances.",
							source,
						)
				if basis == "Non-cash":
					self.covered = True
					self.release_deferred(when)
					self.recognise(
						when,
						self.targets(Decimal(1)),
						"Basis transition" if kind == "transition" else "Invoice or first payment",
						source,
						settlement,
					)
				elif kind == "payment" and not self.covered:
					self.recognise(when, self.targets(self.fraction()), "Payment", source, settlement)

	def credit(self, when, credit, basis):
		previous_gross, previous_profile = self.gross, self.profile.copy()
		changes = profile(credit.components)
		self.gross += decimal(credit.gross)
		for key, component in changes.items():
			previous = self.profile.get(key)
			self.profile[key] = replace(
				component, amount=decimal(component.amount) + (decimal(previous.amount) if previous else 0)
			)
		if self.gross < 0:
			self.calculator.issue("excess_credit", "Credits exceed the original invoice price.", credit)
			return
		refund_due = max(Decimal(0), self.paid - self.gross - self.refund_remaining())
		if basis == "Non-cash":
			self.covered = True
			self.recognise(when, self.targets(Decimal(1)), "Credit adjustment", credit)
			# Cash refunds after non-cash credit recognition carry no further GST.
			self.pending[credit.name] = {
				"gross": refund_due,
				"paid": Decimal(0),
				"amounts": {},
				"released": {},
			}
			return
		if (
			refund_due
			and self.paid < previous_gross
			and not proportional(changes, previous_profile, decimal(credit.gross), previous_gross)
		):
			self.calculator.issue(
				"mixed_credit_refund_allocation",
				"A selective credit with earlier partial payments and a refund needs reviewed allocation evidence for the invoice group.",
				credit,
			)
		if refund_due and self.covered and refund_due < abs(decimal(credit.gross)):
			self.calculator.issue(
				"transition_credit_refund_allocation",
				"A credit spanning previously taxed unpaid debt and a cash refund needs reviewed invoice-group allocation.",
				credit,
			)
		target = self.targets(Decimal(1) if self.covered else self.fraction())
		effective = self.effective_attributed()
		deferred = {}
		for key in set(target) | set(effective):
			difference = target.get(key, Decimal(0)) - effective.get(key, Decimal(0))
			if refund_due and difference < 0:
				deferred[key] = difference
			elif difference:
				self.emit(when, key, difference, "Credit adjustment", credit)
		self.pending[credit.name] = {
			"gross": refund_due,
			"paid": Decimal(0),
			"amounts": deferred,
			"released": {},
		}

	def refund(self, when, credit, settlement):
		amount = -decimal(settlement.amount)
		bucket = self.pending.get(credit.name)
		if amount < 0 or not bucket or amount + bucket["paid"] > bucket["gross"]:
			self.calculator.issue(
				"unmatched_credit_refund",
				"Refund exceeds the cash previously paid for this credit's original invoice.",
				credit,
			)
			return
		bucket["paid"] += amount
		self.paid -= amount
		fraction = bucket["paid"] / bucket["gross"] if bucket["gross"] else Decimal(0)
		for key, value in bucket["amounts"].items():
			target = money(value * fraction)
			difference = target - bucket["released"].get(key, Decimal(0))
			bucket["released"][key] = target
			self.emit(when, key, difference, "Credit refund", credit, settlement)

	def recognise(self, when, target, reason, source, settlement=None):
		effective = self.effective_attributed()
		for key in set(target) | set(effective):
			self.emit(
				when,
				key,
				target.get(key, Decimal(0)) - effective.get(key, Decimal(0)),
				reason,
				source,
				settlement,
			)

	def release_deferred(self, when):
		for bucket in self.pending.values():
			for key, value in bucket["amounts"].items():
				difference = value - bucket["released"].get(key, Decimal(0))
				bucket["released"][key] = value
				self.emit(when, key, difference, "Basis transition adjustment", self.source)
			# Later refunds settle cash only; their tax was attributed at transition.
			bucket["amounts"] = {}
			bucket["released"] = {}

	def emit(self, when, key, amount, reason, source, settlement=None):
		if not amount:
			return
		self.attributed[key] = self.attributed.get(key, Decimal(0)) + amount
		label, account, tax_code = key
		self.calculator.emit(
			Detail(
				when,
				label,
				amount,
				self.calculator.basis(when),
				reason,
				source.doctype,
				source.name,
				settlement.doctype if settlement else "",
				settlement.name if settlement else "",
				settlement.reference if settlement else "",
				account,
				tax_code,
				evidence=source.evidence or self.source.evidence,
				allocated_amount=decimal(settlement.amount) if settlement else Decimal(0),
				source_currency=source.currency,
				conversion_rate=decimal(source.conversion_rate),
			)
		)

	def effective_attributed(self):
		result = dict(self.attributed)
		for bucket in self.pending.values():
			for key, value in bucket["amounts"].items():
				result[key] = result.get(key, Decimal(0)) + value - bucket["released"].get(key, Decimal(0))
		return result

	def refund_remaining(self):
		return sum((bucket["gross"] - bucket["paid"] for bucket in self.pending.values()), Decimal(0))

	def fraction(self):
		return min(self.paid / self.gross, Decimal(1)) if self.gross else Decimal(0)

	def targets(self, fraction):
		result = {key: money(decimal(row.amount) * fraction) for key, row in self.profile.items()}
		for label in {key[0] for key in result}:
			keys = [key for key in result if key[0] == label]
			total = money(sum((decimal(self.profile[key].amount) for key in keys), Decimal(0)) * fraction)
			largest = max(keys, key=lambda key: (abs(decimal(self.profile[key].amount)), key))
			result[largest] += total - sum((result[key] for key in keys), Decimal(0))
		return result

	def events(self):
		events, seen = [], set()
		baseline = day(self.source.baseline_date or self.source.date) if self.source.opening else None
		active = baseline or min([day(self.source.date)] + [day(row.date) for row in self.source.settlements])
		if not self.source.opening:
			events.append((day(self.source.date), 1, self.source.name, "invoice", self.source, None))
		for source in [self.source, *self.credits]:
			if source is not self.source:
				events.append((day(source.date), 2, source.name, "credit", source, None))
			for settlement in source.settlements:
				identity = (settlement.doctype, settlement.name, settlement.reference)
				if any(identity) and identity in seen:
					self.calculator.issue(
						"duplicate_settlement", "A linked settlement was supplied twice.", source
					)
					continue
				seen.add(identity)
				kind = "payment" if source is self.source else "refund"
				events.append((day(settlement.date), 3, str(identity), kind, source, settlement))
		for index, period in enumerate(self.calculator.periods):
			if (
				index
				and period.basis == "Non-cash"
				and self.calculator.periods[index - 1].basis == "Cash"
				and day(period.date) >= active
			):
				events.append((day(period.date), 0, "", "transition", self.source, None))
		return sorted(events)


def profile(components):
	result = {}
	for row in components:
		key = (row.label, row.account, row.tax_code)
		result[key] = replace(
			row, amount=decimal(row.amount) + (decimal(result[key].amount) if key in result else 0)
		)
	return result


def proportional(changes, original, credit_gross, original_gross):
	labels = {key[0] for key in changes} | {key[0] for key in original}
	for label in labels:
		old = sum((decimal(row.amount) for key, row in original.items() if key[0] == label), Decimal(0))
		credit = sum((decimal(row.amount) for key, row in changes.items() if key[0] == label), Decimal(0))
		if abs(credit - old * credit_gross / original_gross) > Decimal("0.01"):
			return False
	return True
