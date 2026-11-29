# 21. The web and other languages

Pulse doesn't have to do everything itself. A hospital already has systems written in
PHP, Java, JavaScript and others. Pulse can **offer** its checked clinical logic to them
as a web service, and **call** other systems over the web.

## Offering functions: api function

Mark a top-level function `api`, and other programs can call it with JSON over HTTP:

<!-- run: call max_daily {"weight": "16 kg"} -->
```pulse
api function max_daily(kg weight): mg {
    return weight * 60 mg/kg;
}
```

```output
{
 "ok": true,
 "result": {
  "value": 960,
  "unit": "mg"
 }
}
```

That was `pulse call`, which runs one call from the terminal:

```sh
pulse call dosing.pulse max_daily '{"weight": "16 kg"}'
```

Every input is checked like Pulse code. A weight in grams is converted, and a height
where a weight is expected is refused:

<!-- run: call max_daily {"weight": 16000} -->
```pulse
api function max_daily(g weight): mg {
    return weight * 60 mg/kg;
}
```

```output
{
 "ok": true,
 "result": {
  "value": 960,
  "unit": "mg"
 }
}
```

<!-- run: call max_daily {"weight": "110 cm"} -->
```pulse
api function max_daily(kg weight): mg {
    return weight * 60 mg/kg;
}
```

```output
{
 "ok": false,
 "error": "DataError",
 "message": "weight: '110 cm' is not in kg (or a unit like it)"
}
```

The reply is always JSON: `{"ok": true, "result": ...}`, or `{"ok": false, "error":
"<Kind>", "message": "..."}` when something was wrong (with `"line"` when the problem
is in the program itself).

## Running a web service: pulse serve

`pulse serve` keeps the program running and answers calls over HTTP:

```sh
pulse serve dosing.pulse --port 8080
```

Then any language can call `POST http://127.0.0.1:8080/api/max_daily`. From PHP:

```php
<?php
$context = stream_context_create(["http" => [
    "method" => "POST",
    "header" => "Content-Type: application/json\r\n",
    "content" => json_encode(["weight" => "16 kg"]),
]]);
$reply = json_decode(file_get_contents("http://127.0.0.1:8080/api/max_daily", false, $context), true);
echo $reply["result"]["value"] . " " . $reply["result"]["unit"];   // 960 mg
```

From Java (11 or newer):

```java
var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:8080/api/max_daily"))
    .POST(HttpRequest.BodyPublishers.ofString("{\"weight\": \"16 kg\"}"))
    .header("Content-Type", "application/json").build();
var reply = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
System.out.println(reply.body());
```

`GET /api` lists every api function and its parameters. Complete PHP and Java clients
are in `examples/api/`.

### Trying the functions in a browser

Open `http://127.0.0.1:8080` in a browser and you get a page that lists every api
function as a card: one box per input with its unit beside it, a **Call** button, and the
JSON reply underneath (green when it worked, red when Pulse refused). Functions limited to
roles show who may call them, and the page asks for a staff name and PIN once. An input
that is a record, such as a `Child`, takes a JSON object: `{"age": 4, "weight": 16}`.

Programs still get JSON from the same address: the page is only sent to browsers, and
`GET /api` always answers with JSON.

## Patient data needs sign-in and roles

An api function whose answer can contain confidential data must say which roles may
call it, with `for`. Callers sign in with a name and PIN from a staff file (headers
`X-Pulse-User` and `X-Pulse-Pin`):

```pulse
class Child {
    confidential String name;
    int age;
}

api function chart_name(int age): String {
    var c = new Child(name: "Ama Owusu", age: age);
    return c.name;
}
```

```output
example.pulse:6:5: error [PHILeak] api function 'chart_name' returns confidential data to anyone who calls it
      6 | api function chart_name(int age): String {
        |     ^
        = hint: only signed-in staff may receive it: add the roles, e.g. "api function chart_name(...): ... for "Doctor", "Nurse""

verification failed: 1 error(s); nothing was executed
for more about an error, run: pulse explain PHILeak
```

Fixed with `for`:

<!-- run: check -->
```pulse
class Child {
    confidential String name;
    int age;
}

api function chart_name(int age): String for "Nurse", "Doctor" {
    var c = new Child(name: "Ama Owusu", age: age);
    return c.name;
}
```

```output
example.pulse: verified OK (units, PHI flow, safety cage)
```

Start the server with the staff list: `pulse serve file.pulse --staff staff.csv`. A
call without a valid sign-in gets HTTP 401, and a call from the wrong role gets 403. Each
call is one transaction and is written to the audit log with the person's name.

The server listens only on this device (127.0.0.1) by default. Put it behind HTTPS
before any data crosses a network.

## Calling other systems: http_get and http_post

```pulse
try {
    String body = http_get("https://lab.example.invalid/api/results/LAB778");
    echo body;
} catch (e) {
    echo "The lab system didn't answer: we'll try again later";
}
```

```output
The lab system didn't answer: we'll try again later
```

`http_post(url, body: text, headers: map)` sends data. Both have a 15 second limit, and
a failure is a `DataError` you can catch, as above.

Pulse refuses to compile a request that would send confidential data, a password
written inside an address (`https://user:secret@...`), or a web call from inside an
agent.

## Try it

1. Write `api function bolus(kg weight): mL` and call it with `pulse call`.
2. Call it with a weight in grams, then with a height.
3. Start `pulse serve` and call it from PHP or with `curl`.

Next: [22. Argon, the Pulse IDE](22-argon.md)
