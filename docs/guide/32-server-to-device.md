# 32. Safety from the server to the device

Pulse is meant to cover what hospitals usually build in three languages: Python for AI,
Java for hospital servers, and C for the devices at the bedside. This chapter shows the
safety features added in versions 2.17 to 2.20, one for each layer, plus the identifier types
that apply everywhere.

| Layer | You write | Pulse makes sure |
| :--- | :--- | :--- |
| everywhere | `type PatientId = Text;` | two kinds of ID never get mixed up |
| AI | `uses news2;` in an agent | the model can only be offered the tools you listed |
| hospital server | `pulse serve --audit trail.jsonl` | every call is recorded in a file that shows any tampering |
| device | `safe alarm;` and `watchdog 2 s;` in a machine | a fault or a silent sensor locks the machine in its safe state |

## Identifiers that can't be mixed up

A hospital number, a drug code and a ward code are all text, so most languages let you pass
one where another belongs. In Pulse each one can be its own type:

```pulse
type HospitalNumber = Text;
type DrugCode = Text;

function Text label(HospitalNumber patient, DrugCode drug) {
    return "give " + drug + " to " + patient;
}

var patient = HospitalNumber("KBTH-7781");
var drug = DrugCode("GENT80");
echo label(patient, drug);
echo label("KBTH-1002", "PCM500");
```

```output
give GENT80 to KBTH-7781
give PCM500 to KBTH-1002
```

You can still pass plain text, as the second call does. What Pulse refuses is passing one kind
of ID where another kind belongs:

<!-- run: check -->
```pulse
type HospitalNumber = Text;
type DrugCode = Text;

function Text label(HospitalNumber patient, DrugCode drug) {
    return "give " + drug + " to " + patient;
}

var patient = HospitalNumber("KBTH-7781");
var drug = DrugCode("GENT80");
echo label(drug, patient);
```

```output
example.pulse:10:12: error [NominalTypeError] argument 'patient' of label(): expected HospitalNumber, got DrugCode
     10 | echo label(drug, patient);
        |            ^
        = hint: DrugCode and HospitalNumber are both text but identify different things
example.pulse:10:18: error [NominalTypeError] argument 'drug' of label(): expected DrugCode, got HospitalNumber
     10 | echo label(drug, patient);
        |                  ^
        = hint: HospitalNumber and DrugCode are both text but identify different things

verification failed: 2 error(s); nothing was executed
for more about an error, run: pulse explain NominalTypeError
```

Comparing two different kinds of ID with `==`, `<` or any other comparison is refused as well.
All of this is checked before the program runs, so it costs nothing at run time.

Units copied from a lab or FHIR system can be written in their UCUM spelling: `250 ug` is the
same as `250 mcg`, `37.2 Cel` is `37.2 degC`, and `wk` and `mo` are weeks and months.

## AI agents may only use the tools they declare

An agent lists the tools it can give a model, once, with `uses`. If a `consult(...)` offers
any other function, `pulse check` stops with a `SafetyCage` error. `pulse audit` shows every
agent's tools, so a reviewer can see what the AI can reach without reading the code. The full
example is in `examples/ai/triage/`: a triage assistant whose model sees only de-identified
vital signs, may call only the NEWS2 score, and can never place a red-flag patient in a low
category. A model that fails or is too slow (`PULSE_MODEL_TIMEOUT`, 60 s by default) sends the
case to a nurse.

## A hospital server that keeps an audit trail

```sh
pulse serve examples/backend/med_orders.pulse --staff examples/backend/staff.csv --audit trail.jsonl
pulse audit --verify trail.jsonl
```

Every call is written to `trail.jsonl` before it runs, and its answer is written after. Each
entry records:

- who called and which function they called;
- the HTTP status: 422 for a broken contract or limit, 401 or 403 for a role that isn't allowed;
- the Pulse version, and the SHA-256 of the program that made the decision.

Each line is chained to the one before it, so `--verify` finds any line that was changed,
deleted or moved. It can't tell if the newest lines were cut off the end, so also keep a copy
of the last hash somewhere else (a backup or a log server) and compare it. To lock the trail with a key, set `PULSE_AUDIT_KEY` in the environment.
Then nobody without the key can rewrite the file and repair the chain. Request values are
never copied into the trail, because they may be patient data.

`pulse audit FILE` also lists the **effects** of each function: whether it reads or writes
records, asks an AI model, uses the network, raises alerts, gives treatment, and so on. It
follows the functions each one calls, so a reviewer sees everything a function can do.

## A device that falls back to a safe state

A state machine for a device can declare a **safe state** and a **watchdog**:

```pulse
machine Monitor {
    states starting, watching, alarm, off;
    final off;
    safe alarm;
    watchdog 2 s;

    int heart_rate limit 0..300 = 0;

    event connect: starting -> watching;
    event reading(int hr): watching -> watching { this.heart_rate = hr; }
    event power_off: starting, watching -> off;

    on enter alarm { alert("MONITOR ALARM: " + this.fault_reason, level: "urgent"); }
}

var m = new Monitor();
m.connect();
m.reading(72);
m.feed();                  // the sensor answered
m.tick(1500 ms);           // 1.5 s pass with no answer: still watching
echo m.state;
m.tick(500 ms);            // 2 s without a feed: the watchdog fires
echo m.state;
m.feed();                  // too late: the alarm is latched
echo m.is_final();
```

```output
watching
ALERT [urgent] MONITOR ALARM: watchdog timeout
alarm
true
```

- `safe alarm;` gives the machine `fault(reason)`. From any state that isn't final, `fault`
  moves the machine to `alarm`, records the reason in `fault_reason` and runs `on enter alarm`.
  `alarm` becomes final, so nothing can leave it.
- `watchdog 2 s;` gives the machine `feed()` and `tick(time)`. Call `tick` from your timer and
  `feed` whenever the sensor answers. Once the ticks since the last `feed` add up to 2 s, the
  machine faults with `"watchdog timeout"`.

`pulse build --target c Monitor.pulse -o monitor.c` turns the same machine into `monitor.h` and
`monitor.c`: plain C99 with no heap. `heart_rate` becomes a `uint16_t`, because 0..300 fits, and
every assignment to it is range-checked. In C, a value out of range latches the alarm and
returns `PULSE_ERR_LIMIT`. Pulse itself stops the program instead. For what the C target
translates (states, guards, field assignments, limits, faults and the watchdog), the Python
engine, the Rust engine and the compiled C give the same results, and the tests check that.
`on enter` actions such as `alert(...)` become hooks that your device code provides. See
`examples/engineering/patient_monitor.pulse` for a complete bedside monitor with requirements,
hazards and tests.

## Try it

1. Add `type WardCode = Text;` to the first example and try comparing a `WardCode` with a
   `DrugCode`. Read the error.
2. In the monitor, call `m.fault("probe disconnected")` straight after `m.connect()`. What is
   `m.fault_reason`?
3. Run `pulse audit examples/ai/triage/triage_cage.pulse` and find the effects of `triage`.

Back to the start: [0. Start here](00-start-here.md)
