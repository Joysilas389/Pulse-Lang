# Saved records

A Pulse program can keep its objects in a database: a SQLite file next to the program, or a
PostgreSQL server. Every save makes a new **version** (nothing is overwritten), every read of a
record is written to the audit log, and doses given are saved too, so dose schedules and daily
maximums work across runs. The tutorial is [17. Saved records](../guide/17-records.md);
PostgreSQL setup is in [POSTGRES.md](../POSTGRES.md).

| Function | Summary |
| :--- | :--- |
| [`records`](#records) | open (or create) the database |
| [`save`](#save) | save an object as a new version |
| [`find`](#find) | every saved record of a class |
| [`find_by_id`](#find_by_id) | one record by its id |
| [`id_of`](#id_of) | the id of a saved record |
| [`versions_of`](#versions_of) | the version history of a record |

A run is one transaction: if the program stops with an error, nothing it saved is kept.

---

## records

```text
records(location: Text, encrypted: Bool = false) -> None
```

Opens the database for the rest of the program. Call it once, near the top.

**Parameters**

- `location` (*Text*): a file name such as `"ward.db"` (relative to the program's folder;
  created if it doesn't exist), or a PostgreSQL address `"postgres://user@host:5432/dbname"`.
  The PostgreSQL password is read from the `PULSE_DB_PASSWORD` environment variable, never
  from the program.
- `encrypted` (*Bool*, named, optional): encrypt every record. The passphrase is read from
  the `PULSE_DB_KEY` environment variable.

**Errors**

- `SecretInCode` (before running): a password written in the address.
- `DataError` (catchable): already open, the database can't be opened, the file was written by
  a newer Pulse, `PULSE_DB_KEY` is missing for an encrypted file, or the passphrase is wrong.

Setting the passphrase (never write it in the program):

| System | Command |
| :--- | :--- |
| Windows CMD | `set PULSE_DB_KEY=a long phrase only you know` |
| Windows PowerShell | `$env:PULSE_DB_KEY = "a long phrase only you know"` |
| macOS, Linux, Termux | `export PULSE_DB_KEY='a long phrase only you know'` |

## save

```text
save(obj) -> None
```

Saves the object. The first save gives it an id (`Class/1`, `Class/2`, ...); later saves of the
same object add a new version with who saved it and when.

**Errors**

- `DataError` (catchable): no `records()` is open, or the object is a de-identified copy.

## find

```text
find(Class) -> List<Class>
```

The latest version of every saved record of the class, in the order they were first saved.
Fields added to the class since a record was saved take their default.

**Errors**

- `DataError` (catchable): no `records()` is open, or a record lacks a new field that has no
  default.

## find_by_id

```text
find_by_id(Class, id: Text) -> Class
```

The record with that id, such as the id held in another record's field.

**Errors**

- `DataError` (catchable): there is no such record.

## id_of

```text
id_of(obj) -> Text
```

The id of a saved record. Store it in another record to link them (for example, a `Vitals`
record that points to its patient), instead of copying the patient's name.

**Errors**

- `DataError` (catchable): the object has not been saved yet.

## versions_of

```text
versions_of(obj) -> List<Text>
```

One line per saved version: number, time and who saved it. Reading the history is recorded as
a view in the audit log.

**Example** for the record functions:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}
class Vitals {
    Text patient;
    degC temperature;
}

records("ward.db");
var ama = new Child(name: "Ama Owusu", age: 4, weight: 16 kg);
save(ama);
save(new Vitals(patient: id_of(ama), temperature: 38.9 degC));
ama.weight = 16.4 kg;
save(ama);

echo id_of(ama);
echo find(Child).length;
echo versions_of(ama).length;
foreach (find(Vitals) as $v) {
    Child c = find_by_id(Child, v.patient);
    echo "{c.age} years: {v.temperature}";
}
```

```output
Child/1
1
2
4 years: 38.9 degC
```

The same program run again finds the records saved the first time:

```pulse
class Child {
    confidential String name;
    int age;
    kg weight;
}
records("ward.db");
echo find(Child).first().weight;
```

```output
16.4 kg
```
