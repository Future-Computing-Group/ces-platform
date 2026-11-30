package fi.oulu.fcg.ces.extensions.http;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.SplittableRandom;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** Source-calibrated joint phase samples for the full-output HTTP worker path. */
public record HttpWorkerConfig(int workers, int responseSlots, long maxResponseBytes,
        long seed, String calibrationSha256, Map<Key, List<Sample>> profiles) {
    public record Key(String workload, int scale) {}
    public record Sample(double dispatch, double execution, double parentReturn,
            double release, double sendDelay, double write) {}
    public record Draw(int index, Sample sample) {}

    public static HttpWorkerConfig parse(JsonObject value, int cores) {
        if (value == null || !value.keySet().equals(Set.of("mode", "workers", "responseSlots",
                "maxResponseBytes", "seed", "calibrationSha256", "profiles"))
                || !"FULL_OUTPUT_HTTP_V1".equals(string(value.get("mode")))
                || !string(value.get("calibrationSha256")).matches("[0-9a-f]{64}"))
            throw new IllegalArgumentException("Invalid full-output HTTP model identity or fields");
        int workers = boundedInt(value.get("workers"), 1, cores);
        int slots = boundedInt(value.get("responseSlots"), workers, 256);
        long maxBytes = boundedInt(value.get("maxResponseBytes"), 1, 1_000_000_000);
        long seed = integer(value.get("seed"));
        if (!value.get("profiles").isJsonArray() || value.getAsJsonArray("profiles").isEmpty())
            throw new IllegalArgumentException("HTTP model requires calibrated profiles");
        Map<Key, List<Sample>> profiles = new HashMap<>();
        for (JsonElement item : value.getAsJsonArray("profiles")) {
            if (!item.isJsonObject() || !item.getAsJsonObject().keySet()
                    .equals(Set.of("workload", "scale", "samples")))
                throw new IllegalArgumentException("Invalid HTTP phase profile");
            JsonObject profile = item.getAsJsonObject();
            String workload = string(profile.get("workload"));
            if (!Set.of("scalar", "image", "compression", "object-retrieval").contains(workload))
                throw new IllegalArgumentException("HTTP V1 requires a supported calibrated workload");
            int scale = boundedInt(profile.get("scale"), 1, 16_777_216);
            if (!profile.get("samples").isJsonArray())
                throw new IllegalArgumentException("HTTP samples must be an array");
            var samples = profile.getAsJsonArray("samples");
            if (samples.isEmpty() || samples.size() > 100_000)
                throw new IllegalArgumentException("HTTP profiles require 1..100000 joint samples");
            var parsed = new java.util.ArrayList<Sample>();
            for (JsonElement row : samples) {
                if (!row.isJsonArray() || row.getAsJsonArray().size() != 6)
                    throw new IllegalArgumentException("HTTP sample needs six ordered phase durations");
                double[] seconds = new double[6];
                for (int index = 0; index < seconds.length; index++) {
                    var field = row.getAsJsonArray().get(index);
                    if (!field.isJsonPrimitive() || !field.getAsJsonPrimitive().isNumber())
                        throw new IllegalArgumentException("HTTP phase duration must be numeric");
                    seconds[index] = field.getAsDouble();
                    if (!Double.isFinite(seconds[index]) || seconds[index] < 0 || seconds[index] > 86400
                            || index == 1 && seconds[index] == 0)
                        throw new IllegalArgumentException("Invalid HTTP phase duration");
                }
                parsed.add(new Sample(seconds[0], seconds[1], seconds[2], seconds[3], seconds[4], seconds[5]));
            }
            if (profiles.putIfAbsent(new Key(workload, scale), List.copyOf(parsed)) != null)
                throw new IllegalArgumentException("Duplicate HTTP workload/scale profile");
        }
        return new HttpWorkerConfig(workers, slots, maxBytes, seed,
                string(value.get("calibrationSha256")), Map.copyOf(profiles));
    }

    public Draw draw(Task task, String node) {
        var samples = profiles.get(new Key(task.getValidationWorkload(), task.getValidationScale()));
        if (samples == null)
            throw new IllegalArgumentException("Task has no calibrated HTTP phase profile");
        long key = seed ^ ((long) task.getId() << 32) ^ node.hashCode();
        int index = new SplittableRandom(key).nextInt(samples.size());
        return new Draw(index, samples.get(index));
    }

    private static int boundedInt(JsonElement value, int minimum, int maximum) {
        long result = integer(value);
        if (result < minimum || result > maximum)
            throw new IllegalArgumentException("HTTP resource count or size outside supported range");
        return (int) result;
    }

    private static long integer(JsonElement value) {
        try {
            if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber())
                throw new IllegalArgumentException("HTTP integer field must be numeric");
            return value.getAsBigDecimal().longValueExact();
        } catch (ArithmeticException failure) {
            throw new IllegalArgumentException("HTTP integer field must be exact", failure);
        }
    }

    private static String string(JsonElement value) {
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isString())
            throw new IllegalArgumentException("HTTP text field must be a string");
        return value.getAsString();
    }
}
