// Calling Pulse from Java 11 or later. Start the service first:
//   pulse serve examples/api/fever_api.pulse --staff examples/api/staff.csv
// then:  java examples/api/Client.java

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

public class Client {
    static final HttpClient http = HttpClient.newHttpClient();

    static String call(String function, String json, String user, String pin) throws Exception {
        HttpRequest.Builder req = HttpRequest.newBuilder(URI.create("http://127.0.0.1:8080/api/" + function))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(json));
        if (user != null) {
            req.header("X-Pulse-User", user).header("X-Pulse-Pin", pin);
        }
        return http.send(req.build(), HttpResponse.BodyHandlers.ofString()).body();
    }

    public static void main(String[] args) throws Exception {
        // No sign-in needed: no names go in or out.
        System.out.println(call("max_daily", "{\"weight\": \"16 kg\"}", null, null));
        System.out.println(call("fever_check",
                "{\"child\": {\"age\": 4, \"weight\": 16, \"temperature\": 39.2}}", null, null));
        // A records clerk may not admit patients: Pulse answers 403 Forbidden.
        System.out.println(call("admit",
                "{\"child\": {\"name\": \"Ama Owusu\", \"age\": 4, \"weight\": 16, \"temperature\": 39.2}}",
                "Kojo Boateng", "1111"));
    }
}
