package fi.oulu.fcg.ces.extensions.http;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.SplittableRandom;
import fi.oulu.fcg.ces.core.taskgenerator.Task;

/** HTTP-only clocks. All server dispatch/execution/return costs belong to workerLifecycle. */
public record HttpTransportConfig(int responseSlots, long maxResponseBytes, long seed,
        String calibrationSha256, Map<Key, List<Sample>> profiles) {
    public record Key(String workload, int scale) {}
    public record Sample(double sendDelay, double write) {}
    public record Draw(int index, Sample sample) {}

    public static HttpTransportConfig parse(JsonObject value, int workers) {
        if (value == null || !value.keySet().equals(Set.of("mode", "responseSlots", "maxResponseBytes",
                "seed", "calibrationSha256", "profiles"))
                || !"CANONICAL_WORKER_HTTP_V1".equals(string(value.get("mode")))
                || !string(value.get("calibrationSha256")).matches("[0-9a-f]{64}"))
            throw new IllegalArgumentException("Invalid canonical HTTP transport contract");
        long slots = integer(value.get("responseSlots")), bytes = integer(value.get("maxResponseBytes"));
        long seed = integer(value.get("seed"));
        if (slots < workers || slots > 256 || bytes < 1 || bytes > 1_000_000_000)
            throw new IllegalArgumentException("Invalid HTTP response capacity");
        if (!value.get("profiles").isJsonArray() || value.getAsJsonArray("profiles").isEmpty())
            throw new IllegalArgumentException("HTTP response timing profiles required");
        Map<Key, List<Sample>> profiles = new HashMap<>();
        for (JsonElement element : value.getAsJsonArray("profiles")) {
            if (!element.isJsonObject() || !element.getAsJsonObject().keySet().equals(Set.of("workload", "scale", "samples")))
                throw new IllegalArgumentException("Invalid HTTP response profile fields");
            JsonObject profile = element.getAsJsonObject();
            String workload = string(profile.get("workload"));
            long scale = integer(profile.get("scale"));
            if (!Set.of("scalar", "image", "compression", "object-retrieval").contains(workload)
                    || scale < 1 || scale > 16_777_216 || !profile.get("samples").isJsonArray())
                throw new IllegalArgumentException("Invalid HTTP workload or scale");
            var samples = new java.util.ArrayList<Sample>();
            for (JsonElement row : profile.getAsJsonArray("samples")) {
                if (!row.isJsonArray() || row.getAsJsonArray().size() != 2)
                    throw new IllegalArgumentException("HTTP transport accepts only send/write durations");
                double[] times = new double[2];
                for (int i = 0; i < 2; i++) {
                    JsonElement number = row.getAsJsonArray().get(i);
                    if (!number.isJsonPrimitive() || !number.getAsJsonPrimitive().isNumber())
                        throw new IllegalArgumentException("HTTP response duration must be numeric");
                    times[i] = number.getAsDouble();
                    if (!Double.isFinite(times[i]) || times[i] < 0 || times[i] > 86400)
                        throw new IllegalArgumentException("Invalid HTTP response duration");
                }
                samples.add(new Sample(times[0], times[1]));
            }
            if (samples.isEmpty() || samples.size() > 100000
                    || profiles.putIfAbsent(new Key(workload, (int) scale), List.copyOf(samples)) != null)
                throw new IllegalArgumentException("Empty or duplicate HTTP response profile");
        }
        return new HttpTransportConfig((int) slots, bytes, seed, string(value.get("calibrationSha256")), Map.copyOf(profiles));
    }

    public Draw draw(Task task, String node) {
        var samples = profiles.get(new Key(task.getValidationWorkload(), task.getValidationScale()));
        if (samples == null) throw new IllegalArgumentException("Uncalibrated HTTP response shape");
        int index = new SplittableRandom(seed ^ ((long) task.getId() << 32) ^ node.hashCode()).nextInt(samples.size());
        return new Draw(index, samples.get(index));
    }
    private static long integer(JsonElement value) {
        try {
            if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber())
                throw new IllegalArgumentException("HTTP integer must be numeric");
            return value.getAsBigDecimal().longValueExact();
        } catch (ArithmeticException ex) { throw new IllegalArgumentException("Invalid HTTP integer", ex); }
    }
    private static String string(JsonElement value) {
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isString())
            throw new IllegalArgumentException("HTTP string required");
        return value.getAsString();
    }
}
