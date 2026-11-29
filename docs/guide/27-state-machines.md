# 27. State machines

Many things in a hospital move through **states**: an infusion pump is idle, running, paused
or alarming; a lab specimen is collected, in transit, received, resulted or rejected; an
admission is booked, arrived, admitted, discharged. Only some moves make sense. A rejected
specimen can't be resulted. A finished infusion can't be paused.

Code that keeps the state in a Text field and changes it with assignments lets every bug
through: a typo (`"runing"`), a move that should be impossible, a state that nothing ever
leaves. A `machine` declares the states and the allowed moves once, Pulse checks the whole
picture before running, and every move is recorded in the audit log.

## A first machine

```pulse
machine Specimen {
    states collected, in_transit, received, resulted, rejected;
    final resulted, rejected;

    event send: collected -> in_transit;
    event arrive: in_transit -> received;
    event result: received -> resulted;
    event reject: collected, in_transit, received -> rejected;
}

var blood = new Specimen();
echo blood.state;
blood.send();
blood.arrive();
echo blood.state;
blood.result();
echo blood.state;
echo blood.history;
```

```output
collected
received
resulted
[collected, in_transit, received, resulted]
```

The parts:

| Write | Means |
| :--- | :--- |
| `states a, b, c;` | the states; the **first one is where every new machine starts** |
| `final b, c;` | states where the story ends: nothing can happen after them |
| `event name: a -> b;` | a move from `a` to `b`, made by calling `name()` |
| `event name: a, b -> c;` | the same event works from several states |
| `event name: * -> c;` | from **any** state that is not final |

Every machine gets these for free:

| Use | Gives |
| :--- | :--- |
| `m.state` | the current state (an enum, here `SpecimenState`) |
| `m.history` | every state so far, oldest first |
| `m.can("send")` | whether that event is allowed right now |
| `m.is_final()` | whether the machine has reached a final state |
| `m.send()` | make the move (one function per event) |

## Impossible moves are refused

An event that isn't allowed in the current state stops with `TransitionError`:

```pulse
machine Specimen {
    states collected, in_transit, received, resulted, rejected;
    final resulted, rejected;

    event send: collected -> in_transit;
    event arrive: in_transit -> received;
    event result: received -> resulted;
    event reject: collected, in_transit, received -> rejected;
}

var s = new Specimen();
s.send();
s.reject();
s.result();
```

```output
example.pulse:7:11: runtime error [TransitionError] Specimen: event 'result' is not allowed when the state is rejected
      7 |     event result: received -> resulted;
        |           ^
```

Unlike a broken contract, a refused move is something a program may expect and handle,
such as a nurse pressing a button twice, so `try ... catch` can catch it. Or ask first with
`can()`:

```pulse
machine Specimen {
    states collected, in_transit, received, resulted, rejected;
    final resulted, rejected;

    event send: collected -> in_transit;
    event arrive: in_transit -> received;
    event result: received -> resulted;
    event reject: collected, in_transit, received -> rejected;
}

var s = new Specimen();
s.send();
s.reject();

try {
    s.result();
} catch (e) {
    echo "not done: " + e;
}

if (s.can("result")) {
    s.result();
} else {
    echo "can't report a result for a specimen that is " + s.state;
}
```

```output
not done: Specimen: event 'result' is not allowed when the state is rejected
can't report a result for a specimen that is rejected
```

Pulse also checks the event name you give `can()`, so `s.can("reslt")` is a `NameError`
with a "did you mean" hint.

## Only events change the state

The state can be read but not set. This keeps every change going through the rules:

```pulse
machine Specimen {
    states collected, in_transit, received, resulted, rejected;
    final resulted, rejected;

    event send: collected -> in_transit;
    event arrive: in_transit -> received;
    event result: received -> resulted;
    event reject: collected, in_transit, received -> rejected;
}

var s = new Specimen();
s.state = SpecimenState.resulted;
```

```output
example.pulse:12:3: error [MachineError] the state of machine Specimen only changes through its events
     12 | s.state = SpecimenState.resulted;
        |   ^
        = hint: call an event, e.g. send()

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain MachineError
```

## Pulse checks the whole machine

Before running, Pulse treats the machine as a map of states and arrows and refuses it if:

- a state can **never be reached** from the start (dead code, or a missing event),
- a state that is not final has **no way out** (the pump would be stuck there for ever),
- an event leaves a **final** state,
- an event or `final` names a state that **doesn't exist** (with a "did you mean"), or
- the same event is written twice.

```pulse
machine Admission {
    states booked, arrived, admitted, discharged, transferred, cancelled;
    final discharged;

    event arrive: booked -> arrived;
    event admit: arrived -> admitted;
    event discharge: admitted -> dischraged;
    event transfer: admitted -> transferred;
}
```

```output
example.pulse:7:34: error [MachineError] machine Admission has no state 'dischraged'
      7 |     event discharge: admitted -> dischraged;
        |                                  ^
        = hint: did you mean 'discharged'?

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain MachineError
```

Fixing the spelling shows the next problems: `transferred` has no way out, and `cancelled`
can't be reached:

```pulse
machine Admission {
    states booked, arrived, admitted, discharged, transferred, cancelled;
    final discharged;

    event arrive: booked -> arrived;
    event admit: arrived -> admitted;
    event discharge: admitted -> discharged;
    event transfer: admitted -> transferred;
}
```

```output
example.pulse:2:51: error [MachineError] machine Admission would be stuck in 'transferred': no event leaves it
      2 |     states booked, arrived, admitted, discharged, transferred, cancelled;
        |                                                   ^
        = hint: add an event from 'transferred', or mark it final: final transferred;
example.pulse:2:64: error [MachineError] state 'cancelled' of machine Admission can never be reached from 'booked'
      2 |     states booked, arrived, admitted, discharged, transferred, cancelled;
        |                                                                ^
        = hint: add an event that leads to it, or remove it

verification failed: 2 error(s); nothing was executed
for more about an error, run: pulse explain MachineError
```

## Events with values, guards and actions

An event can take parameters, have a `when` guard that must be true, and run a block of
code when it happens. The block runs before the state changes, and can set the machine's
own fields. A machine can have fields and functions just like a class:

```pulse
machine Pump {
    states idle, running, paused, alarm, done;
    final done;

    mL/hours rate = 0 mL/hours;
    mL infused = 0 mL;

    event start(mL/hours r): idle -> running when r > 0 mL/hours and r <= 999 mL/hours {
        this.rate = r;
    }
    event pause: running -> paused;
    event resume: paused -> running;
    event occlusion: running, paused -> alarm;
    event clear: alarm -> paused;
    event finish(mL total): running -> done {
        this.infused = total;
    }
    event stop: * -> done;

    function Text describe() {
        return "{this.state} at {this.rate}";
    }
}

var pump = new Pump();
pump.start(125 mL/hours);
echo pump.describe();
pump.occlusion();
echo pump.can("resume");
pump.clear();
pump.resume();
pump.finish(1000 mL);
echo pump.describe() + ", infused " + pump.infused;
echo pump.history;

var other = new Pump();
other.start(0 mL/hours);
```

```output
running at 125 mL/hours
false
done at 125 mL/hours, infused 1000 mL
[idle, running, alarm, paused, running, done]
example.pulse:8:51: runtime error [TransitionError] Pump: event 'start' refused: r > 0 mL/hours and r <= 999 mL/hours is false
      8 |     event start(mL/hours r): idle -> running when r > 0 mL/hours and r <= 999 mL/hours {
        |                                                   ^
```

A false guard is a `TransitionError` that quotes the guard, so the person reading the error
sees which rule refused the move.

## Doing something on entering a state

`on enter state { ... }` runs every time the machine arrives in that state, whichever event
brought it there. It is the place for alerts:

```pulse
machine Pump {
    states idle, running, alarm, done;
    final done;

    event start: idle -> running;
    event occlusion: running -> alarm;
    event air_in_line: running -> alarm;
    event clear: alarm -> running;
    event stop: * -> done;

    on enter alarm {
        alert("Pump alarm: check the line", level: "urgent", key: "pump");
    }
    on enter running {
        clear_alert("pump");
    }
}

function Number active() {
    return alerts().count(a -> a.status == "active");
}

var p = new Pump();
p.start();
p.air_in_line();
echo "active alerts: " + active();
p.clear();
echo "active alerts: " + active();
```

```output
ALERT [urgent] Pump alarm: check the line
active alerts: 1
active alerts: 0
```

## A match on the state is checked too

The state is an enum, so a `match` (chapter 25) or `switch` on it must handle every state.
Add a state to the machine later, and Pulse points at every place that forgot it:

```pulse
machine Specimen {
    states collected, in_transit, received, resulted, rejected;
    final resulted, rejected;

    event send: collected -> in_transit;
    event arrive: in_transit -> received;
    event result: received -> resulted;
    event reject: collected, in_transit, received -> rejected;
}

function Text label(Specimen s) {
    return match s.state {
        collected, in_transit -> "on its way"
        received              -> "in the lab"
        resulted              -> "ready"
        rejected              -> "please repeat the test"
    };
}

var s = new Specimen();
s.send();
echo label(s);
s.reject();
echo label(s);
```

```output
on its way
please repeat the test
```

## Every move is in the audit log

A machine's state is a field, and Pulse records every field change in the tamper-evident
audit log (chapter 15). So a machine gives you a full, verifiable record of what happened,
with no extra code:

```pulse
machine Consent {
    states requested, given, withdrawn;
    final withdrawn;

    event give: requested -> given;
    event withdraw: requested, given -> withdrawn;
}

var c = new Consent();
c.give();
c.withdraw();

audit_log();
echo verify_audit();
```

```output
  #1 field_update: object=Consent, field=state, old=requested, new=given, line=5  [0dce9067a2a5]
  #2 field_update: object=Consent, field=state, old=given, new=withdrawn, line=6  [1aa977e6120a]
true
```

## Rules

- A machine name is a class name; its states form an enum called `<Name>State`.
- Events become functions with no return value. An event's block can't `return`: the state
  changes after it.
- `state` and `history` can't be set by assignment, nor given to `Name(...)`: a machine
  always starts in its first state.
- `can(event)` looks only at the current state, not at `when` guards (a guard may need
  values that only the event's call has).
- Names a machine makes itself (`state`, `history`, `can`, `is_final`) can't be used for its
  own fields, functions or events.

## Summary

- `machine` declares states, final states and the events that move between them.
- Pulse proves every state can be reached and that no non-final state is a trap.
- Impossible moves stop with `TransitionError`, which can be caught; `can()` asks first.
- Guards (`when`), event blocks and `on enter` hooks hold the clinical rules and alerts.
- Every move is in the audit log.

Next: [28. Your own units](28-custom-units.md)
