# 30. Putting it together: an early-warning system

This chapter builds one program from the tools of chapters 25 to 29: a ward early-warning
system that scores observations, decides how worried to be, escalates through a proven
workflow, pages the outreach team over an unreliable network and works out a drip rate.
Each tool does the job it is best at:

| Job | Tool | What Pulse proves before running |
| :--- | :--- | :--- |
| score each observation | `match` with bands (ch. 25) | no gaps, no overlaps in any scoring table |
| turn a score into a response | `match` on a number, `requires` (ch. 26) | every score has a response |
| escalate step by step | `machine` (ch. 27) | every step is reachable, none is a trap |
| page the team | `retry` (ch. 29) | only catchable errors are retried |
| maintenance fluids | `unit gtt` (ch. 28), `ensures` | drops, mL and hours never mix up |

As always, this is for learning: it is not a validated clinical tool.

## The program

```pulse
unit gtt = 0.05 mL;

/// One set of observations.
class Obs {
    breaths/min rr limit 0 breaths/min .. 80 breaths/min;
    percent spo2 limit 50 percent .. 100 percent;
    mmHg sbp limit 30 mmHg .. 300 mmHg;
    bpm hr limit 0 bpm .. 300 bpm;
    degC temp limit 25 degC .. 45 degC;
}

/// The early-warning score: each table is proven complete and non-overlapping.
function Number score(Obs o) ensures result >= 0 {
    var rr = match o.rr {
        < 9 breaths/min                    -> 3
        9 breaths/min ..< 12 breaths/min   -> 1
        12 breaths/min ..< 21 breaths/min  -> 0
        21 breaths/min ..< 25 breaths/min  -> 2
        >= 25 breaths/min                  -> 3
    };
    var spo2 = match o.spo2 {
        < 92 percent               -> 3
        92 percent ..< 94 percent  -> 2
        94 percent ..< 96 percent  -> 1
        >= 96 percent              -> 0
    };
    var sbp = match o.sbp {
        < 91 mmHg             -> 3
        91 mmHg ..< 101 mmHg  -> 2
        101 mmHg ..< 111 mmHg -> 1
        111 mmHg ..< 220 mmHg -> 0
        >= 220 mmHg           -> 3
    };
    var hr = match o.hr {
        < 41 bpm             -> 3
        41 bpm ..< 51 bpm    -> 1
        51 bpm ..< 91 bpm    -> 0
        91 bpm ..< 111 bpm   -> 1
        111 bpm ..< 131 bpm  -> 2
        >= 131 bpm           -> 3
    };
    var temp = match o.temp {
        < 35.1 degC              -> 3
        35.1 degC ..< 36.1 degC  -> 1
        36.1 degC ..< 38.1 degC  -> 0
        38.1 degC ..< 39.1 degC  -> 1
        >= 39.1 degC             -> 2
    };
    return rr + spo2 + sbp + hr + temp;
}

enum Response { routine, nurse, doctor, emergency }

function Response response(Number s) requires s >= 0 {
    return match s {
        0 ..< 1  -> Response.routine
        1 ..< 5  -> Response.nurse
        5 ..< 7  -> Response.doctor
        >= 7     -> Response.emergency
        else     -> Response.emergency
    };
}

/// The escalation workflow on the ward.
machine Escalation {
    states watching, nurse_review, doctor_review, outreach, stood_down;
    final stood_down;

    event concern: watching -> nurse_review;
    event escalate: nurse_review -> doctor_review;
    event call_team: watching, nurse_review, doctor_review -> outreach;
    event settle: nurse_review, doctor_review, outreach -> watching;
    event discharge: watching -> stood_down;

    on enter outreach {
        alert("Outreach team called", level: "critical", key: "news");
    }
    on enter watching {
        clear_alert("news");
    }
}

/// A pager that sometimes can't get through.
class Pager {
    Number fails_first;
    Number tries = 0;
    function void page(Text who) {
        this.tries += 1;
        if (this.tries <= this.fails_first) {
            throw "no signal";
        }
        echo "  paged " + who + " (try " + this.tries + ")";
    }
}

function void act(Escalation e, Response r, Pager pager) {
    switch (r) {
        case emergency -> {
            if (e.can("call_team")) {
                e.call_team();
                retry 4 times every 30 s backoff 2 {
                    pager.page("outreach team");
                } else (why) {
                    echo "  PAGER FAILED (" + why + "): call 2222";
                }
            }
        }
        case doctor -> {
            if (e.can("concern")) { e.concern(); }
            if (e.can("escalate")) { e.escalate(); }
        }
        case nurse -> {
            if (e.can("concern")) { e.concern(); }
        }
        case routine -> {
            if (e.can("settle")) { e.settle(); }
        }
    }
}

function gtt/min drip_rate(mL volume, hours time)
    requires volume > 0 mL and time > 0 hours
    ensures result < 200 gtt/min else "too fast for a gravity set: use a pump"
{
    return (volume / time).to(gtt/min);
}

// ---- a night on the ward -----------------------------------------------------
var night = [
    new Obs(rr: 16 breaths/min, spo2: 97 percent, sbp: 124 mmHg, hr: 82 bpm, temp: 37.1 degC),
    new Obs(rr: 21 breaths/min, spo2: 95 percent, sbp: 118 mmHg, hr: 96 bpm, temp: 38.2 degC),
    new Obs(rr: 24 breaths/min, spo2: 93 percent, sbp: 104 mmHg, hr: 112 bpm, temp: 38.7 degC),
    new Obs(rr: 28 breaths/min, spo2: 91 percent, sbp: 96 mmHg, hr: 128 bpm, temp: 39.2 degC),
    new Obs(rr: 18 breaths/min, spo2: 96 percent, sbp: 116 mmHg, hr: 88 bpm, temp: 37.6 degC)
];

var ward = new Escalation();
var pager = new Pager(fails_first: 2);
List<Number> scores = [];
for (Obs o : night) {
    var s = score(o);
    scores.append(s);
    act(ward, response(s), pager);
    echo "{now().to(hours)}: score {s}, " + response(s) + " -> " + ward.state;
    wait(2 hours);
}

echo "worrying scores (5 or more): " + (scores |> .count(x -> x >= 5));
echo "path: " + ward.history;
echo "fluids: " + round(drip_rate(1000 mL, 8 hours), 0);
```

```output
0 hours: score 0, routine -> watching
2 hours: score 5, doctor -> doctor_review
ALERT [critical] Outreach team called
  paged outreach team (try 3)
4.025 hours: score 8, emergency -> outreach
6.025 hours: score 12, emergency -> outreach
8.025 hours: score 0, routine -> watching
worrying scores (5 or more): 3
path: [watching, nurse_review, doctor_review, outreach, watching]
fluids: 42 gtt/min
```

Things to notice in the output:

- At 2 hours the score of 5 took the workflow through `nurse_review` to `doctor_review`
  (the history shows both steps).
- The pager failed twice and got through on the third try. The 30 s and 60 s waits moved
  Pulse's clock, which is why every time after that is 1.5 minutes (0.025 hours) later.
- When the patient settled, the workflow went back to `watching`, which cleared the alert.
- Every scoring table was checked before the first patient was scored.

## Tests for it

Tests (chapter 19) are where tables and workflows earn their keep. These check the band
edges, the place where bugs hide, and the workflow's refusals:

<!-- run: test -->
```pulse
function Number spo2_points(percent s) {
    return match s {
        < 92 percent               -> 3
        92 percent ..< 94 percent  -> 2
        94 percent ..< 96 percent  -> 1
        >= 96 percent              -> 0
    };
}

machine Escalation {
    states watching, nurse_review, outreach, stood_down;
    final stood_down;
    event concern: watching -> nurse_review;
    event call_team: watching, nurse_review -> outreach;
    event settle: nurse_review, outreach -> watching;
    event discharge: watching -> stood_down;
}

test "band edges belong to the band above" {
    assert spo2_points(91.9 percent) == 3;
    assert spo2_points(92 percent) == 2;
    assert spo2_points(95.99 percent) == 1;
    assert spo2_points(96 percent) == 0;
}

test "outreach can be called from watching, but not after discharge" {
    var e = new Escalation();
    assert e.can("call_team");
    e.discharge();
    assert e.is_final();
    assert throws "TransitionError" { e.call_team(); }
}

test "settling returns to watching" {
    var e = new Escalation();
    e.concern();
    e.settle();
    assert e.state == EscalationState.watching;
    assert e.history.length == 3;
}
```

```output
  PASS  band edges belong to the band above
  PASS  outreach can be called from watching, but not after discharge
  PASS  settling returns to watching

3 passed, 0 failed
```

## Try it

1. Change the SpO2 table so that one band is written `92 percent .. 94 percent` instead of
   `..<`, and read what Pulse says.
2. Add a state `palliative` to the machine, reached from `doctor_review`. What does Pulse
   ask you to decide about it?
3. Set the pager's `fails_first` to 9 and see the fallback.
4. Ask for 1000 mL in 1 hour from `drip_rate` and read the contract's message.

Next: [31. Requirements, hazards and traceability](31-requirements.md)
