#!/usr/bin/env sh
# Runs every example: passing programs, programs the verifier rejects, and runtime safety stops.
cd "$(dirname "$0")"
for f in examples/*.pulse examples/errors/*.pulse examples/runtime/*.pulse; do
  echo "================================================================"
  echo "\$ pulse run $f"
  PYTHONPATH=. python3 -m pulse run "$f" 2>&1
  echo "(exit code $?)"
done
echo "================================================================"
echo "\$ pulse run --mock examples/ai/05_answers.json examples/ai/05_ai_dosing.pulse"
PYTHONPATH=. python3 -m pulse run --mock examples/ai/05_answers.json examples/ai/05_ai_dosing.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run --mock examples/sepsis/answers.json examples/sepsis/sepsis_monitor.pulse"
PYTHONPATH=. python3 -m pulse run --mock examples/sepsis/answers.json examples/sepsis/sepsis_monitor.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run --mock examples/heart_failure/answers.json examples/heart_failure/hf_team.pulse"
PYTHONPATH=. python3 -m pulse run --mock examples/heart_failure/answers.json examples/heart_failure/hf_team.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run --mock examples/fever/ward_answers.json examples/fever/ward.pulse"
PYTHONPATH=. python3 -m pulse run --mock examples/fever/ward_answers.json examples/fever/ward.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run --mock examples/fever/ward_fhir_answers.json examples/fever/ward_fhir.pulse"
PYTHONPATH=. python3 -m pulse run --mock examples/fever/ward_fhir_answers.json examples/fever/ward_fhir.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run --mock examples/claims/answers.json examples/claims/claims_audit.pulse"
PYTHONPATH=. python3 -m pulse run --mock examples/claims/answers.json examples/claims/claims_audit.pulse 2>&1
echo "(exit code $?)"
for ex in triage labs diagnosis; do
  echo "================================================================"
  echo "\$ pulse run --mock examples/clinic/${ex}_answers.json examples/clinic/${ex}.pulse"
  PYTHONPATH=. python3 -m pulse run --mock "examples/clinic/${ex}_answers.json" "examples/clinic/${ex}.pulse" 2>&1
  echo "(exit code $?)"
done
echo "================================================================"
echo "\$ pulse run examples/java_style/fever_ward.pulse"
PYTHONPATH=. python3 -m pulse run examples/java_style/fever_ward.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run examples/tools/handover.pulse"
PYTHONPATH=. python3 -m pulse run examples/tools/handover.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse call examples/api/fever_api.pulse fever_check '{...}'"
PYTHONPATH=. python3 -m pulse call examples/api/fever_api.pulse fever_check '{"child": {"age": 4, "weight": 16, "temperature": 39.2}}' 2>&1
echo "(exit code $?)"
rm -f examples/api/fever_api.db
echo "================================================================"
echo "\$ pulse run examples/topics/triage_ward.pulse  &&  pulse test examples/topics/triage_ward.pulse"
PYTHONPATH=. python3 -m pulse run examples/topics/triage_ward.pulse 2>&1
PYTHONPATH=. python3 -m pulse test examples/topics/triage_ward.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run examples/hospital/hospital.pulse"
PYTHONPATH=. python3 -m pulse run examples/hospital/hospital.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ pulse run examples/monitor/picu_monitor.pulse"
PYTHONPATH=. python3 -m pulse run examples/monitor/picu_monitor.pulse 2>&1
echo "(exit code $?)"
echo "================================================================"
echo "\$ PULSE_DB_KEY=demo pulse run examples/ehr/clinic_ehr.pulse"
PULSE_DB_KEY=demo PYTHONPATH=. python3 -m pulse run examples/ehr/clinic_ehr.pulse 2>&1
echo "(exit code $?)"
rm -f examples/ehr/clinic.db
echo "================================================================"
echo "\$ pulse run examples/v17/sepsis_unit.pulse  &&  pulse test ...  &&  pulse doc ..."
PYTHONPATH=. python3 -m pulse run examples/v17/sepsis_unit.pulse 2>&1
PYTHONPATH=. python3 -m pulse test examples/v17/sepsis_unit.pulse 2>&1
PYTHONPATH=. python3 -m pulse doc examples/v17/sepsis_unit.pulse -o - 2>&1 | head -20
echo "(exit code $?)"
