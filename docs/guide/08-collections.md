# 8. Lists, maps, sets and queues

One variable can hold many values. Pulse has four kinds of **collection**:

| Collection | Holds | Medical example |
| :--- | :--- | :--- |
| `List<T>` | values in order, duplicates allowed | the doses given today |
| `Map<K, V>` | a value for each key | free beds per ward |
| `Set<T>` | values without duplicates | the beds in use |
| `Queue<T>` | values waiting their turn, optionally by priority | the triage queue |

The type between `<` and `>` says what the collection holds: `List<mg>` is a list of
doses in milligrams. Every item must have that type.

## Lists

```pulse
List<mg> doses = [240 mg, 250 mg, 240 mg];

echo doses;
echo doses[0];             // the first item is at position 0
echo doses.length;
echo sum(doses);
echo doses.contains(250 mg);
```

```output
[240 mg, 250 mg, 240 mg]
240 mg
3
730 mg
true
```

Change a list:

```pulse
List<Text> beds = ["A1", "A2"];
beds.append("A3");          // add at the end
beds.insert(0, "A0");       // add at a position
echo beds;
beds[1] = "B1";             // replace an item
echo beds;
var removed = beds.remove_at(2);
echo "removed {removed}, left {beds}";
echo beds.first();
echo beds.last();
echo beds.index_of("A3");
echo beds.slice(1, 3);      // positions 1 and 2, as a new list
beds.reverse();
echo beds;
beds.sort();
echo beds;
beds.clear();
echo beds.is_empty();
```

```output
[A0, A1, A2, A3]
[A0, B1, A2, A3]
removed A2, left [A0, B1, A3]
A0
A3
2
[B1, A3]
[A3, B1, A0]
[A0, A3, B1]
true
```

An empty list needs its type written, because Pulse can't guess what it will hold:

```pulse
List<degC> temps = [];
temps.append(38.2 degC);
echo temps;
```

```output
[38.2 degC]
```

Reading a position that doesn't exist stops the program with an `IndexError`, rather
than quietly giving a wrong value:

```pulse
List<Text> beds = ["A1", "A2"];
echo beds[5];
```

```output
example.pulse:2:10: runtime error [IndexError] index 5 out of range for list of length 2
      2 | echo beds[5];
        |          ^
```

Lists of units keep their units in calculations. `sum` adds them, and the list methods
with lambdas from chapter 7 (`filter`, `map`, `any`, `all`, `count`, `sort_by`) work on any
list.

## Maps

A **map** links each **key** to a **value**, like a dictionary links a word to its
meaning. Keys are `Text` or numbers.

```pulse
Map<Text, Number> freeBeds = {"Paediatrics": 3, "Maternity": 0};

echo freeBeds["Paediatrics"];
freeBeds["Surgery"] = 5;           // add a new key
freeBeds.put("Maternity", 1);      // change a value (Java style)
echo freeBeds;
echo freeBeds.has("ICU");
echo freeBeds.get("ICU", 0);       // a default when the key is missing
echo freeBeds.keys();
echo freeBeds.values();
freeBeds.remove("Surgery");
echo freeBeds.length;
```

```output
3
{Paediatrics: 3, Maternity: 1, Surgery: 5}
false
0
[Paediatrics, Maternity, Surgery]
[3, 1, 5]
2
```

Reading a missing key with `[...]` stops with a `KeyError`. Use `has` or `get` with a
default when a key might be missing.

Maps can hold any value type, including units and lists:

```pulse
Map<Text, List<mg>> given = {};
given["Bed A1"] = [240 mg, 240 mg];
given["Bed A2"] = [120 mg];

foreach ($given as $bed => $doses) {
    echo "{bed}: {doses.length} dose(s), total {sum(doses)}";
}
```

```output
Bed A1: 2 dose(s), total 480 mg
Bed A2: 1 dose(s), total 120 mg
```

## Sets

A **set** holds each value at most once. Adding a value that is already there does
nothing:

```pulse
Set<Text> inUse = set(["A1", "A2"]);
inUse.add("A3");
inUse.add("A1");           // already there: no change
echo inUse.length;
echo inUse.contains("A2");
inUse.remove("A2");
echo inUse.values();
```

```output
3
true
[A1, A3]
```

## Queues

A **queue** gives values back in the order they arrived: first in, first out. With a
priority it becomes a triage queue: lower priorities come out first, and equal
priorities keep their arrival order. An enum's first value is its lowest priority
number, so it comes out first:

```pulse
enum Triage { emergency, priority, queue }

Queue<Text> waiting = queue();
waiting.push("Esi (routine)", priority: Triage.queue);
waiting.push("Kojo (breathing fast)", priority: Triage.emergency);
waiting.push("Ama (high fever)", priority: Triage.priority);
waiting.push("Yaw (cut finger)", priority: Triage.queue);

echo "Next: {waiting.peek()}";
while (!waiting.is_empty()) {
    echo waiting.pop();
}
```

```output
Next: Kojo (breathing fast)
Kojo (breathing fast)
Ama (high fever)
Esi (routine)
Yaw (cut finger)
```

`peek()` looks at the next item without taking it; `pop()` takes it.

## Copying versus sharing

Assigning a list to another variable doesn't copy it. Both names point to the same list,
so a change through one is seen through the other. Use `slice(0)` for a real copy:

```pulse
List<mg> today = [240 mg];
List<mg> same = today;
List<mg> copy = today.slice(0);
today.append(240 mg);
echo same;
echo copy;
```

```output
[240 mg, 240 mg]
[240 mg]
```

## Try it

1. Make a list of respiratory rates and print the highest with `sort` and `last`.
2. Make a map from bed to patient age, and print each bed with its age.
3. Put four children into a triage queue and print them in the order they will be seen.

Next: [9. Classes and objects](09-classes.md)
