"""Exact arithmetic and stable identities for GST reporting."""

import hashlib
import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal


def decimal(value) -> Decimal:
	return Decimal(str(value))


def money(value) -> Decimal:
	return decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def day(value) -> date:
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value))


def fingerprint(value) -> str:
	return hashlib.sha256(
		json.dumps(_canonical(value), sort_keys=True, separators=(",", ":")).encode()
	).hexdigest()


def _canonical(value):
	if is_dataclass(value):
		return _canonical(asdict(value))
	if isinstance(value, dict):
		return {str(key): _canonical(item) for key, item in value.items()}
	if isinstance(value, tuple | list):
		return sorted((_canonical(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True))
	if isinstance(value, Decimal):
		return format(value.normalize(), "f")
	if isinstance(value, date | datetime):
		return value.isoformat()
	return value
