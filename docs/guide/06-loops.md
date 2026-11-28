# 6. Loops

A **loop** repeats a block of code. Pulse has the loops of PHP and Java, plus a simple
`for ... in` form.

## Going through a list

The most common loop goes through every item of a list:

```pulse
List<Text> beds = ["A1", "A2", "A3"];

foreach ($beds as $bed) {          // PHP style
    echo "Check bed {bed}";
}
for (String bed : beds) {          // Java style
    echo "Chart bed {bed}";
}
for bed in beds {                  // Pulse style
    echo "Clean bed {bed}";
}
```

```output
Check bed A1
Check bed A2
Check bed A3
Chart bed A1
Chart bed A2
Chart bed A3
Clean bed A1
Clean bed A2
Clean bed A3
```

All three do the same thing: `bed` takes each value in turn.

## Counting

The classic counting loop, as in Java and PHP:

```pulse
for (int i = 1; i <= 3; i++) {
    echo "Dose {i} of 3";
}
```

```output
Dose 1 of 3
Dose 2 of 3
Dose 3 of 3
```

It has three parts: start (`int i = 1`), keep going while (`i <= 3`), and after each
round (`i++`, which adds 1 to `i`).

`range(n)` gives the numbers 0 to n-1, and `range(a, b)` gives a to b-1:

```pulse
for (n in range(3)) { echo n; }
echo range(2, 6);
```

```output
0
1
2
[2, 3, 4, 5]
```

## Going through a map

A map links keys to values (chapter 8). `foreach` can give you both:

```pulse
Map<Text, Number> freeBeds = {"Paediatrics": 3, "Maternity": 0, "Surgery": 5};

foreach ($freeBeds as $ward => $free) {
    echo "{ward}: {free} free";
}
```

```output
Paediatrics: 3 free
Maternity: 0 free
Surgery: 5 free
```

## while: repeat until something changes

`while` repeats as long as a condition is true:

```pulse
var temp = 39.4 degC;
int hours = 0;

while (temp >= 38 degC) {
    temp -= 0.5 degC;        // the same as: temp = temp - 0.5 degC
    hours++;
}
echo "Below 38 degC after {hours} hours: {temp}";
```

```output
Below 38 degC after 3 hours: 37.9 degC
```

`+=`, `-=`, `*=` and `/=` change a variable using its own value. `++` adds 1 and `--`
subtracts 1.

## break and continue

`break` leaves the loop at once. `continue` skips to the next round:

```pulse
List<Number> spo2 = [97, 96, 95, 88, 94];

for (int i = 0; i < spo2.length; i++) {
    if (spo2[i] >= 95) { continue; }     // fine: skip to the next reading
    echo "Reading {i + 1}: SpO2 {spo2[i]}";
    if (spo2[i] < 90) {
        echo "Below 90: call the doctor";
        break;                           // stop checking
    }
}
```

```output
Reading 4: SpO2 88
Below 90: call the doctor
```

## Loops that never end are stopped

A loop whose condition never becomes false would run forever. In a clinical system that
means a frozen screen. Pulse stops any loop after ten million rounds with a `LoopLimit`
error:

<!-- run: no -->
```pulse
var temp = 39 degC;
while (temp > 38 degC) {
    temp += 0.1 degC;       // oops: going up, not down
}
```

(This example is not run here because it takes a few seconds to reach the limit.)

## Try it

1. Print "Dose 1" to "Dose 4" with a counting loop.
2. Given a list of temperatures, print only those of 38 degC or more.
3. Count how many temperatures in the list are fevers, and print the count.

Next: [7. Functions](07-functions.md)
