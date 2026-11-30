package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import java.util.*;

/**
 * Worker post delay or state-conditioned notification when selected by V6.
 * Both use first-use and idle history frozen at admission. Later tasks select
 * a measured age bin and fail outside its declared support.
 */
final class WorkerPostProfile {
    record Draw(double seconds, String category) {
    }

    private record Bin(double lower, double upper, WorkerControlDelay delay) {
    }

    private final WorkerControlDelay first;
    private final List<Bin> later = new ArrayList<>();

    private WorkerPostProfile(JsonObject o) {
        if (o == null || !o.keySet().equals(Set.of("first", "later")))
            throw new IllegalArgumentException("Post profile requires first and later");
        first = WorkerControlDelay.parse(o.get("first"));
        if (!o.get("later").isJsonArray() || o.getAsJsonArray("later").isEmpty()
                || o.getAsJsonArray("later").size() > 100000)
            throw new IllegalArgumentException("Post activity bins required");
        double lower = 0;
        for (JsonElement item : o.getAsJsonArray("later")) {
            if (!item.isJsonObject()
                    || !item.getAsJsonObject().keySet().equals(Set.of("lowerSeconds", "upperSeconds", "delay")))
                throw new IllegalArgumentException("Invalid post activity bin");
            JsonObject b = item.getAsJsonObject();
            double a = number(b.get("lowerSeconds")), z = number(b.get("upperSeconds"));
            if (a != lower || z <= a || z > 86400)
                throw new IllegalArgumentException("Discontinuous post support");
            later.add(new Bin(a, z, WorkerControlDelay.parse(b.get("delay"))));
            lower = z;
        }
    }

    static WorkerPostProfile parse(JsonObject o) {
        return new WorkerPostProfile(o);
    }

    private static double number(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()
                || !Double.isFinite(e.getAsDouble()))
            throw new IllegalArgumentException("Finite post boundary required");
        return e.getAsDouble();
    }

    Draw sample(boolean initial, double age, String node, int slot, int task) {
        return sample(initial, age, node, slot, task, "V5-post");
    }

    // The caller supplies idle age as observed at admission. Purpose separates
    // draws when this class is reused for post-processing and notification.
    Draw sample(boolean initial, double age, String node, int slot, int task, String purpose) {
        // Include slot and purpose so post and notification have separate draw identities.
        String identity = node + ":" + slot;
        if (initial)
            return new Draw(first.sample(purpose + "-first", identity, task), "first");
        if (!Double.isFinite(age) || age < 0)
            throw new IllegalArgumentException("Invalid post idle history");
        for (int i = 0; i < later.size(); i++) {
            Bin b = later.get(i);
            if (age >= b.lower() && (age < b.upper() || i == later.size() - 1 && age == b.upper()))
                return new Draw(b.delay().sample(purpose + "-age-" + i, identity, task), "age-" + i);
        }
        throw new IllegalArgumentException("Unsupported post idle: " + age);
    }
}
