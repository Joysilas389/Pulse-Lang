# Collections

Pulse has four collection types. All of them are generic: the type in angle brackets says what
they hold, and the checker refuses anything else.

| Type | Create | Holds |
| :--- | :--- | :--- |
| [`List<T>`](#list) | `[a, b, c]` | values in order; duplicates allowed |
| [`Map<K, V>`](#map) | `{"key": value}` | values looked up by a key |
| [`Set<T>`](#set) | `set([a, b])` | values without duplicates |
| [`Queue<T>`](#queue) | `queue()` | values taken out by priority |

`range()` and `sum()` are in [Numbers and maths](math.md). Looping over a collection
(`foreach`, `for ... in`) is in [Statements](../reference/statements.md).

---

## List

```text
List<T> name = [v1, v2, ...];
```

| Member | Returns | Summary |
| :--- | :--- | :--- |
| `l[i]` | `T` | the item at position `i` (from 0); `IndexError` if there is none |
| `l[i] = x` | | replace an item |
| `.length` | `Number` | number of items |
| `.append(x)` | | add `x` at the end |
| `.insert(i, x)` | | add `x` at position `i` |
| `.remove_at(i)` | `T` | remove and return the item at `i` |
| `.contains(x)` | `Bool` | whether `x` is in the list |
| `.index_of(x)` | `Number` | position of the first `x`, or -1 |
| `.first()`, `.last()` | `T` | first or last item; `IndexError` when empty |
| `.is_empty()` | `Bool` | whether there are no items |
| `.slice(a, b)` | `List<T>` | the items from `a` up to, not including, `b` |
| `.sort()` | | sort in place (numbers, quantities of one kind, or `Text`) |
| `.reverse()` | | reverse in place |
| `.clear()` | | remove every item |
| `.join(sep)` | `Text` | join a `List<Text>` with `sep` between items |
| `.filter(x -> cond)` | `List<T>` | the items for which `cond` is true |
| `.map(x -> expr)` | `List<U>` | `expr` for every item |
| `.any(x -> cond)`, `.all(x -> cond)` | `Bool` | whether some / every item passes |
| `.count(x -> cond)` | `Number` | how many items pass |
| `.sort_by(x -> key)` | | sort in place, ordered by `key` |

`removeAt`, `indexOf` and `isEmpty` are accepted as other names.

**Errors**

- `TypeError` (before running): an item of the wrong type, `sort()` on items that cannot be
  ordered, or `join()` on a list that is not `List<Text>`.
- `IndexError` (catchable): a position that does not exist, or `first()`/`last()` of an
  empty list.

### Adding, removing and reading

```pulse
List<Text> beds = ["A1", "A2"];
beds.append("A4");
beds.insert(2, "A3");
echo beds;
echo beds.length;
echo beds[0] + " to " + beds.last();
var gone = beds.remove_at(0);
echo gone + " removed: " + beds;
echo beds.index_of("A3");
echo beds.contains("A1");
```

```output
[A1, A2, A3, A4]
4
A1 to A4
A1 removed: [A2, A3, A4]
1
false
```

### Sorting, slicing and joining

```pulse
List<degC> temps = [38.2 degC, 36.9 degC, 39.1 degC, 37.4 degC];
temps.sort();
echo temps;
echo temps.slice(1, 3);
temps.reverse();
echo temps.first();
List<Text> names = ["Ama", "Kojo", "Esi"];
echo names.join(", ");
```

```output
[36.9 degC, 37.4 degC, 38.2 degC, 39.1 degC]
[37.4 degC, 38.2 degC]
39.1 degC
Ama, Kojo, Esi
```

### Lambdas: filter, map, any, all, count, sort_by

A lambda is written `x -> expression` (PHP style: `fn($x) => expression`). Its parameter
takes the type of the list's items. `filter` and `map` give a new list; `sort_by`, like
`sort`, changes the list itself.

```pulse
List<degC> temps = [38.2 degC, 36.9 degC, 39.1 degC, 37.4 degC];
echo temps.filter(t -> t >= 38 degC);
echo temps.map(t -> round(t - 37 degC, 1));
echo temps.any(t -> t >= 39 degC);
echo temps.all(t -> t >= 36 degC);
echo temps.count(t -> t >= 38 degC);
List<Text> names = ["Kojo", "Ama", "Esi"];
names.sort_by(n -> n.length);
echo names;
```

```output
[38.2 degC, 39.1 degC]
[1.2 degC, -0.1 degC, 2.1 degC, 0.4 degC]
true
true
2
[Ama, Esi, Kojo]
```

### Empty lists

```pulse
List<mg> doses = [];
echo doses.is_empty();
try {
    echo doses.first();
} catch (Exception e) {
    echo e;
}
```

```output
true
first() of an empty list
```

---

## Map

```text
Map<K, V> name = {k1: v1, k2: v2, ...};
```

Keys are usually `Text`. Iteration order is the order in which keys were added.

| Member | Returns | Summary |
| :--- | :--- | :--- |
| `m[k]` | `V` | the value for `k`; `KeyError` if there is none |
| `m[k] = v` | | add or replace |
| `.put(k, v)` | | add or replace |
| `.get(k, default)` | `V` | the value for `k`, or `default` |
| `.has(k)` | `Bool` | whether `k` is a key |
| `.remove(k)` | | remove `k` and its value |
| `.keys()`, `.values()` | `List` | the keys or the values, in order |
| `.length` | `Number` | number of keys |
| `.is_empty()` | `Bool` | whether there are no keys |

```pulse
Map<Text, Number> beds = {"Ward 1": 12, "Ward 2": 8};
beds["Ward 3"] = 10;
beds.put("Ward 1", 14);
echo beds["Ward 1"];
echo beds.get("ICU", 0);
echo beds.has("Ward 2");
beds.remove("Ward 2");
echo beds.keys();
echo beds.values();
foreach ($beds as $ward => $count) {
    echo ward + ": " + count;
}
try {
    echo beds["ICU"];
} catch (Exception e) {
    echo e;
}
```

```output
14
0
true
[Ward 1, Ward 3]
[14, 10]
Ward 1: 14
Ward 3: 10
key ICU is not in the map
```

---

## Set

```text
Set<T> name = set([v1, v2, ...]);
Set<T> name = set();
```

A collection without duplicates. Adding a value that is already there does nothing.

| Member | Returns | Summary |
| :--- | :--- | :--- |
| `.add(x)` | | add `x` |
| `.contains(x)` | `Bool` | whether `x` is in the set |
| `.remove(x)` | | remove `x` |
| `.values()` | `List<T>` | the values, in the order they were added |
| `.length` | `Number` | number of values |
| `.is_empty()` | `Bool` | whether there are no values |

```pulse
Set<Text> allergies = set(["penicillin", "latex"]);
allergies.add("penicillin");
allergies.add("sulfa");
echo allergies.length;
echo allergies.contains("latex");
allergies.remove("latex");
echo allergies.values();
```

```output
3
true
[penicillin, sulfa]
```

---

## Queue

```text
Queue<T> name = queue();
```

A priority queue: `pop()` always gives the item with the lowest priority value first. Items
with equal priority come out in the order they were pushed. The priority is a `Number` or an
enum value; enum values are ordered as they are declared, so the first value is the most
urgent.

| Member | Returns | Summary |
| :--- | :--- | :--- |
| `.push(x, priority: p)` | | add `x` with priority `p` |
| `.pop()` | `T` | remove and return the most urgent item |
| `.peek()` | `T` | the most urgent item, without removing it |
| `.values()` | `List<T>` | the items in the order they would come out |
| `.length` | `Number` | number of items |
| `.is_empty()` | `Bool` | whether there are no items |

**Errors**

- `IndexError` (catchable): `pop()` or `peek()` on an empty queue.

```pulse
enum Triage { emergency, priority, queue }

Queue<Text> waiting = queue();
waiting.push("Kofi, sprained ankle", priority: Triage.queue);
waiting.push("Ama, fitting", priority: Triage.emergency);
waiting.push("Esi, high fever", priority: Triage.priority);
echo waiting.peek();
while (!waiting.is_empty()) {
    echo waiting.pop();
}
```

```output
Ama, fitting
Ama, fitting
Esi, high fever
Kofi, sprained ankle
```
