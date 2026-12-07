"""Value objects shared by GST source adapters and the pure calculator."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class Component:
	label: str
	amount: Decimal
	account: str = ""
	tax_code: str = ""
	key: str = ""


@dataclass(frozen=True)
class Settlement:
	date: date
	amount: Decimal
	doctype: str = ""
	name: str = ""
	reference: str = ""


@dataclass(frozen=True)
class Source:
	doctype: str
	name: str
	date: date
	gross: Decimal
	components: tuple[Component, ...]
	settlements: tuple[Settlement, ...] = ()
	opening: bool = False
	prior_attributed: tuple[Component, ...] = ()
	baseline_date: date | None = None
	prior_settled: Decimal = Decimal(0)
	currency: str = "AUD"
	conversion_rate: Decimal = Decimal(1)
	evidence: str = ""
	return_against: str = ""


@dataclass(frozen=True)
class BasisPeriod:
	date: date
	basis: str


@dataclass(frozen=True)
class Evidence:
	"""Reviewed amounts already attributed to a date, in AUD, independent of basis."""

	name: str
	date: date
	components: tuple[Component, ...]
	reason: str
	source_doctype: str = ""
	source_name: str = ""
	settlement_doctype: str = ""
	settlement_name: str = ""
	source_currency: str = "AUD"
	conversion_rate: Decimal = Decimal(1)
	allocated_amount: Decimal = Decimal(0)
	override_source: bool = False


@dataclass(frozen=True)
class Diagnostic:
	code: str
	message: str
	doctype: str = ""
	name: str = ""
	blocking: bool = True


@dataclass(frozen=True)
class Detail:
	date: date
	label: str
	amount: Decimal
	basis: str
	reason: str
	source_doctype: str = ""
	source_name: str = ""
	settlement_doctype: str = ""
	settlement_name: str = ""
	reference: str = ""
	account: str = ""
	tax_code: str = ""
	evidence: str = ""
	key: str = ""
	component_key: str = ""
	allocated_amount: Decimal = Decimal(0)
	source_currency: str = "AUD"
	conversion_rate: Decimal = Decimal(1)


@dataclass
class CalculationResult:
	details: list[Detail] = field(default_factory=list)
	diagnostics: list[Diagnostic] = field(default_factory=list)
	input_fingerprint: str = ""

	@property
	def totals(self) -> dict[str, Decimal]:
		result = {}
		for line in self.details:
			result[line.label] = result.get(line.label, Decimal(0)) + line.amount
		return result

	@property
	def valid(self) -> bool:
		return not any(issue.blocking for issue in self.diagnostics)
