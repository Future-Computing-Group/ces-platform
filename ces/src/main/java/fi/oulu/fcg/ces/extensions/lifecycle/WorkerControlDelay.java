package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Set;

/**
 * Immutable delay in seconds, configured as a constant or an empirical sample
 * bank. Zero is valid, including for events at the same simulation time.
 */
final class WorkerControlDelay {
    private final double[] seconds;
    private final long seed;

    private WorkerControlDelay(double[] seconds, long seed) {
        this.seconds = seconds.clone();
        this.seed = seed;
    }

    // FIXED uses a one-element bank. EMPIRICAL retains all source values and a seed.
    static WorkerControlDelay parse(JsonElement element) {
        if (element == null || !element.isJsonObject())
            throw new IllegalArgumentException("Control delay must be an object");
        JsonObject object = element.getAsJsonObject();
        if (!object.has("mode") || !object.get("mode").isJsonPrimitive()
                || !object.get("mode").getAsJsonPrimitive().isString())
            throw new IllegalArgumentException("Control delay needs a mode");
        String mode = object.get("mode").getAsString();
        if (mode.equals("FIXED") && object.keySet().equals(Set.of("mode", "seconds")))
            return new WorkerControlDelay(new double[]{seconds(object.get("seconds"))}, 0);
        if (!mode.equals("EMPIRICAL") || !object.keySet().equals(Set.of("mode", "seconds", "seed"))
                || !object.get("seconds").isJsonArray() || object.getAsJsonArray("seconds").isEmpty()
                || object.getAsJsonArray("seconds").size() > 100000)
            throw new IllegalArgumentException("Empirical control delay needs 1..100000 samples and a seed");
        long seed;
        try {
            if (!object.get("seed").isJsonPrimitive() || !object.get("seed").getAsJsonPrimitive().isNumber())
                throw new IllegalArgumentException("Control-delay seed must be an integer");
            seed = object.get("seed").getAsBigDecimal().longValueExact();
        } catch (ArithmeticException ex) {
            throw new IllegalArgumentException("Control-delay seed must be an integer", ex);
        }
        if (seed < 0) throw new IllegalArgumentException("Control-delay seed must be nonnegative");
        double[] values = new double[object.getAsJsonArray("seconds").size()];
        for (int i = 0; i < values.length; i++) values[i] = seconds(object.getAsJsonArray("seconds").get(i));
        return new WorkerControlDelay(values, seed);
    }

    private static double seconds(JsonElement element) {
        if (element == null || !element.isJsonPrimitive() || !element.getAsJsonPrimitive().isNumber())
            throw new IllegalArgumentException("Control delay must be numeric");
        double value = element.getAsDouble();
        if (!Double.isFinite(value) || value < 0 || value > 86400)
            throw new IllegalArgumentException("Control delay must be finite and in 0..86400 seconds");
        return value;
    }

    // Select by seed, component, node and task, independent of the order of other draws.
    double sample(String component, String node, int taskId) {
        if (seconds.length == 1) return seconds[0];
        String key = seed + "\0" + component + "\0" + node + "\0" + taskId;
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(key.getBytes(StandardCharsets.UTF_8));
            return seconds[(int) Math.floorMod(ByteBuffer.wrap(hash).getLong(), (long) seconds.length)];
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is required for deterministic delay sampling", ex);
        }
    }
}
