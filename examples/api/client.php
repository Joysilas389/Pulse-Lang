<?php
// Calling Pulse from PHP. Start the service first:
//   pulse serve examples/api/fever_api.pulse --staff examples/api/staff.csv
// then:  php examples/api/client.php

function pulse_call(string $function, array $args, ?string $user = null, ?string $pin = null): array {
    $headers = "Content-Type: application/json\r\n";
    if ($user !== null) {
        $headers .= "X-Pulse-User: $user\r\nX-Pulse-Pin: $pin\r\n";
    }
    $context = stream_context_create(["http" => [
        "method" => "POST",
        "header" => $headers,
        "content" => json_encode($args),
        "ignore_errors" => true,          // still read the JSON body on 4xx replies
    ]]);
    $body = file_get_contents("http://127.0.0.1:8080/api/$function", false, $context);
    return json_decode($body, true);
}

// No sign-in needed: no names go in or out.
$reply = pulse_call("fever_check", ["child" => ["age" => 4, "weight" => 16, "temperature" => 39.2]]);
if ($reply["ok"]) {
    $r = $reply["result"];
    echo "Fever: " . ($r["fever"] ? "yes" : "no") . "\n";
    echo "Suggested dose: {$r["dose"]["value"]} {$r["dose"]["unit"]} ({$r["status"]})\n";
}

// Pulse checks units and limits: 160 kg for a child is refused.
$bad = pulse_call("fever_check", ["child" => ["age" => 4, "weight" => 160, "temperature" => 39.2]]);
echo "Refused: {$bad["message"]}\n";

// Staff only: admit and give, signed in as a nurse.
$admit = pulse_call("admit", ["child" => ["name" => "Ama Owusu", "age" => 4, "weight" => 16, "temperature" => 39.2]],
                    "Akua Mensah", "1234");
$id = $admit["result"];
echo "Admitted as $id\n";
$given = pulse_call("give", ["id" => $id], "Akua Mensah", "1234");
echo "Dose status: {$given["result"]["status"]}\n";
