"""The Pulse Verification Engine.

Runs before any code executes and rejects programs that:
  * mix incompatible clinical units (mg + mL, comparing mg to a bare number, ...)
  * swap nominal clinical types (SystolicBP vs DiastolicBP)
  * leak `confidential` PHI to an output sink, directly or via an implicit flow
  * hand raw (non-deidentified) patient data to an AI `agent`
  * return agent output without a reasoning trace (`because`)
  * expose an agent output type that no `constraint` guards
  * violate declared physiological `limit`s with a literal value
plus ordinary type errors (unknown names/fields, wrong argument types, missing returns).

The checker is split by concern into one file each (core, declarations, type_rules,
unit_rules, privacy, contracts, match_rules, statements, expressions, calls). Checker
combines them; this package exports the same names the single file used to.
"""
from __future__ import annotations

from .base import *  # noqa: F401,F403
from .base import _const_eval, _fhir_problems  # noqa: F401
from .core import CoreRules
from .declarations import DeclarationsRules
from .type_rules import TypeRules
from .unit_rules import UnitRules
from .privacy import PrivacyRules
from .contracts import ContractsRules
from .match_rules import MatchRules
from .statements import StatementsRules
from .expressions import ExpressionsRules
from .calls import CallsRules


class Checker(CoreRules, DeclarationsRules, TypeRules, UnitRules, PrivacyRules, ContractsRules, MatchRules,
              StatementsRules, ExpressionsRules, CallsRules):
    """The Pulse Verification Engine: every rule, from all the parts above."""


def check(prog: A.Program) -> tuple[list[Diagnostic], Symbols]:
    return Checker().check(prog)
