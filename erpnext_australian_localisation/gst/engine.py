"""Pure, chronological GST attribution for Full and Simpler BAS.

Source components describe the tax composition of the gross balance represented
by the source. Opening prior attribution describes that same balance, not an
unrelated historical invoice total. Special-rule evidence is already expressed
as reviewed AUD amounts at its legally attributable date by the source adapter.
"""

from dataclasses import replace
from decimal import Decimal

from .models import CalculationResult, Detail, Diagnostic
from .money import day, decimal, fingerprint, money

VERSION = "2"


def calculate(sources, basis_periods, start_date, end_date, evidence=(), diagnostics=()):
	"""Compute deterministic report lines without querying or modifying Frappe."""
	return Calculator(sources, basis_periods, start_date, end_date, evidence, diagnostics).run()


class Calculator:
	def __init__(self, sources, basis_periods, start_date, end_date, evidence, diagnostics):
		self.start, self.end = day(start_date), day(end_date)
		self.sources = tuple(_normalise_source(source, self.end) for source in sources)
		self.periods = sorted(
			(
				replace(period, date=day(period.date))
				for period in basis_periods
				if day(period.date) <= self.end
			),
			key=lambda item: item.date,
		)
		self.evidence = tuple(
			replace(
				item,
				date=day(item.date),
				components=_normalise_components(item.components),
				conversion_rate=decimal(item.conversion_rate),
				allocated_amount=decimal(item.allocated_amount),
			)
			for item in evidence
			if day(item.date) <= self.end
		)
		self.result = CalculationResult(diagnostics=list(diagnostics))
		self.result.input_fingerprint = fingerprint(
			{
				"version": VERSION,
				"sources": self.sources,
				"basis": self.periods,
				"start": self.start,
				"end": self.end,
				"evidence": self.evidence,
				"diagnostics": diagnostics,
			}
		)

	def run(self):
		if not self._validate_configuration():
			return self.result
		from .credits import CreditCalculator

		seen = set()
		credits = {}
		available = {(source.doctype, source.name) for source in self.sources}
		for source in self.sources:
			if source.return_against:
				key = (source.doctype, source.return_against)
				if key not in available:
					self.issue(
						"missing_credit_original", "The credit's original source is unavailable.", source
					)
				else:
					credits.setdefault(key, []).append(source)
		for source in sorted(self.sources, key=lambda item: (item.doctype, item.name)):
			identity = (source.doctype, source.name)
			if identity in seen:
				self.issue("duplicate_source", "The same source was supplied twice.", source)
				continue
			seen.add(identity)
			if source.return_against and (source.doctype, source.return_against) in available:
				continue
			if identity in credits:
				if SourceCalculator(self, source)._validate():
					CreditCalculator(self, source, credits[identity]).run()
			else:
				SourceCalculator(self, source).run()
		self._overrides(credits, available)
		self._evidence()
		self.result.details.sort(
			key=lambda item: (item.date, item.source_doctype, item.source_name, item.key)
		)
		return self.result

	def basis(self, when):
		matches = [period.basis for period in self.periods if day(period.date) <= when]
		return matches[-1] if matches else None

	def emit(self, detail):
		if self.start <= detail.date <= self.end and (detail.amount or detail.evidence):
			self.result.details.append(replace(detail, key=fingerprint(detail)))

	def issue(self, code, message, source=None):
		self.result.diagnostics.append(
			Diagnostic(code, message, source.doctype if source else "", source.name if source else "")
		)

	def _validate_configuration(self):
		if self.start > self.end:
			self.issue("invalid_period", "The report end date precedes its start date.")
		if not self.periods or not self.basis(self.start):
			self.issue("missing_basis", "No GST accounting basis applies at the report start date.")
		if any(period.basis not in {"Cash", "Non-cash"} for period in self.periods):
			self.issue("invalid_basis", "GST basis must be Cash or Non-cash.")
		if len({day(period.date) for period in self.periods}) != len(self.periods):
			self.issue("duplicate_basis", "Only one GST basis may take effect on a date.")
		return not any(
			issue.code in {"invalid_period", "missing_basis", "invalid_basis", "duplicate_basis"}
			for issue in self.result.diagnostics
		)

	def _evidence(self):
		seen = set()
		for item in sorted(self.evidence, key=lambda value: (day(value.date), value.name)):
			if item.name in seen:
				self.issue("duplicate_evidence", f"Evidence {item.name} was supplied twice.")
				continue
			seen.add(item.name)
			when = day(item.date)
			if not self.start <= when <= self.end:
				continue
			for component in _components(item.components).values():
				self.emit(
					Detail(
						when,
						component.label,
						money(component.amount),
						self.basis(when),
						item.reason,
						item.source_doctype,
						item.source_name,
						item.settlement_doctype,
						item.settlement_name,
						account=component.account,
						tax_code=component.tax_code,
						evidence=item.name,
						component_key=component.key,
						allocated_amount=decimal(item.allocated_amount),
						source_currency=item.source_currency,
						conversion_rate=decimal(item.conversion_rate),
					)
				)

	def _overrides(self, credits, available):
		seen = set()
		for item in self.evidence:
			if not item.override_source or not self.start <= day(item.date) <= self.end:
				continue
			key = (item.source_doctype, item.source_name)
			original = next((source for source in self.sources if (source.doctype, source.name) == key), None)
			if (
				key not in available
				or item.source_doctype not in {"Sales Invoice", "Purchase Invoice"}
				or original.return_against
			):
				self.issue(
					"invalid_period_override",
					"A period override must identify its available original invoice.",
				)
				continue
			if key in seen:
				self.issue(
					"duplicate_period_override",
					"Only one reviewed period result may override an invoice group.",
				)
				continue
			seen.add(key)
			labels = {component.label for component in item.components}
			complete = (
				{"G1", "1A"}.issubset(labels)
				if key[0] == "Sales Invoice"
				else "1B" in labels and bool(labels & {"G10", "G11"})
			)
			if not complete:
				self.issue(
					"incomplete_period_override",
					"A period override requires gross and GST labels, including explicit zero tax.",
				)
				continue
			group = {key} | {(credit.doctype, credit.name) for credit in credits.get(key, [])}
			self.result.details = [
				line for line in self.result.details if (line.source_doctype, line.source_name) not in group
			]
			resolvable = {
				"mixed_credit_refund_allocation",
				"transition_credit_refund_allocation",
				"unclaimed_purchase_credit_allocation",
			}
			self.result.diagnostics = [
				issue
				for issue in self.result.diagnostics
				if issue.code not in resolvable or (issue.doctype, issue.name) not in group
			]


class SourceCalculator:
	def __init__(self, calculator, source):
		self.calculator, self.source = calculator, source
		self.components = _components(source.components)
		self.prior = _components(source.prior_attributed)
		self.recognised = {
			key: money(self.prior[key].amount) if key in self.prior else Decimal(0) for key in self.components
		}
		self.attribution_floor = dict(self.recognised)
		self.paid = decimal(source.prior_settled)
		self.gross = decimal(source.gross)
		self.baseline = day(source.baseline_date or source.date) if source.opening else None
		self.deferred_purchase_tax = set()

	def run(self):
		if not self._validate():
			return
		for when, _priority, _identity, kind, settlement in self._events():
			if when > self.calculator.end:
				continue
			basis = self.calculator.basis(when)
			if not basis:
				self.calculator.issue(
					"missing_source_basis", "A source event predates the GST basis history.", self.source
				)
				continue
			if kind == "settlement":
				self.paid += decimal(settlement.amount)
				if self.paid / self.gross > 1:
					self.calculator.issue(
						"overallocated_source", "Settlements exceed the source gross amount.", self.source
					)
			if basis == "Non-cash":
				self._recognise(
					when,
					Decimal(1),
					"Basis transition" if kind == "transition" else "Invoice or first payment",
					settlement,
				)
			elif kind == "settlement":
				self._recognise(when, min(self.paid / self.gross, Decimal(1)), "Payment", settlement)

	def _validate(self):
		if not self.components:
			self.calculator.issue(
				"missing_tax_composition", "The source has no reviewed BAS components.", self.source
			)
			return False
		if not self.gross:
			self.calculator.issue(
				"zero_gross", "A source with BAS components must have a nonzero gross amount.", self.source
			)
			return False
		if not 0 <= self.paid / self.gross <= 1:
			self.calculator.issue(
				"invalid_prior_settlement",
				"Prior settlements contradict the represented source gross.",
				self.source,
			)
			return False
		if set(self.prior) - set(self.components):
			self.calculator.issue(
				"unmatched_baseline", "Prior attribution has components absent from the source.", self.source
			)
			return False
		for key, component in self.components.items():
			amount, prior = decimal(component.amount), self.recognised[key]
			if prior and (not amount or prior / amount < 0 or abs(prior) > abs(amount)):
				self.calculator.issue(
					"invalid_baseline",
					"Prior attribution exceeds or contradicts the source component.",
					self.source,
				)
				return False
		for settlement in self.source.settlements:
			if decimal(settlement.amount) / self.gross < 0:
				self.calculator.issue(
					"settlement_direction",
					"Refunds must refer to their credit source, not reduce an invoice payment.",
					self.source,
				)
				return False
			if self.baseline and day(settlement.date) < self.baseline:
				self.calculator.issue(
					"settlement_before_baseline",
					"Opening settlements must not precede the opening baseline.",
					self.source,
				)
				return False
		if self.baseline and self.calculator.basis(self.baseline) == "Non-cash":
			changed = any(
				day(period.date) == self.baseline
				and index
				and self.calculator.periods[index - 1].basis == "Cash"
				for index, period in enumerate(self.calculator.periods)
			)
			if not changed:
				incomplete = {
					key
					for key, value in self.components.items()
					if self.recognised[key] != money(value.amount)
				}
				self.deferred_purchase_tax = {
					key for key in incomplete if self.source.doctype == "Purchase Invoice" and key[0] == "1B"
				}
				if incomplete - self.deferred_purchase_tax:
					self.calculator.issue(
						"incomplete_noncash_opening",
						"An existing non-cash opening balance requires its prior GST attribution.",
						self.source,
					)
					return False
		return True

	def _events(self):
		settlements = sorted(
			self.source.settlements,
			key=lambda item: (day(item.date), item.doctype, item.name, item.reference),
		)
		active = self.baseline or min([day(self.source.date)] + [day(item.date) for item in settlements])
		events = [] if self.source.opening else [(day(self.source.date), 1, "", "invoice", None)]
		seen = set()
		for settlement in settlements:
			identity = (settlement.doctype, settlement.name, settlement.reference)
			if any(identity) and identity in seen:
				self.calculator.issue(
					"duplicate_settlement", "A settlement allocation was supplied twice.", self.source
				)
				continue
			seen.add(identity)
			events.append((day(settlement.date), 2, str(identity), "settlement", settlement))
		for index, period in enumerate(self.calculator.periods):
			if (
				index
				and period.basis == "Non-cash"
				and self.calculator.periods[index - 1].basis == "Cash"
				and day(period.date) >= active
			):
				events.append((day(period.date), 0, "", "transition", None))
		return sorted(events)

	def _recognise(self, when, fraction, reason, settlement):
		targets = self._targets(fraction)
		for key, component in self.components.items():
			if key in self.deferred_purchase_tax:
				# An unclaimed opening input credit needs explicit dated claim evidence.
				continue
			target = targets[key]
			previous = self.recognised[key]
			# A prior non-cash attribution survives a later switch to cash.
			if abs(target) < abs(self.attribution_floor[key]):
				target = self.attribution_floor[key]
			if self.calculator.basis(when) == "Non-cash":
				self.attribution_floor[key] = target
			if target == previous:
				continue
			amount = target - previous
			self.recognised[key] = target
			self.calculator.emit(
				Detail(
					when,
					component.label,
					amount,
					self.calculator.basis(when),
					reason,
					self.source.doctype,
					self.source.name,
					settlement.doctype if settlement else "",
					settlement.name if settlement else "",
					settlement.reference if settlement else "",
					component.account,
					component.tax_code,
					evidence=self.source.evidence,
					component_key=component.key,
					allocated_amount=decimal(settlement.amount) if settlement else Decimal(0),
					source_currency=self.source.currency,
					conversion_rate=decimal(self.source.conversion_rate),
				)
			)

	def _targets(self, fraction):
		targets = {
			key: money(decimal(component.amount) * fraction) for key, component in self.components.items()
		}
		labels = {component.label for component in self.components.values()}
		for label in labels:
			keys = [key for key, component in self.components.items() if component.label == label]
			total = sum((decimal(self.components[key].amount) for key in keys), Decimal(0))
			residual = money(total * fraction) - sum((targets[key] for key in keys), Decimal(0))
			# Keep each label equal to its cumulative paid share, including sub-cent splits.
			largest = max(keys, key=lambda key: (abs(decimal(self.components[key].amount)), key))
			targets[largest] += residual
		return targets


def _components(components):
	result = {}
	for component in components:
		key = (component.label, component.account, component.tax_code, component.key)
		if key in result:
			result[key] = replace(result[key], amount=decimal(result[key].amount) + decimal(component.amount))
		else:
			result[key] = component
	return result


def _normalise_source(source, end):
	settlements = tuple(
		replace(item, date=day(item.date), amount=decimal(item.amount))
		for item in source.settlements
		if day(item.date) <= end
	)
	return replace(
		source,
		date=day(source.date),
		gross=decimal(source.gross),
		components=_normalise_components(source.components),
		settlements=settlements,
		prior_attributed=_normalise_components(source.prior_attributed),
		baseline_date=day(source.baseline_date) if source.baseline_date else None,
		prior_settled=decimal(source.prior_settled),
		conversion_rate=decimal(source.conversion_rate),
	)


def _normalise_components(components):
	return tuple(replace(component, amount=decimal(component.amount)) for component in components)
