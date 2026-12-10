package fi.oulu.fcg.ces.extensions.execution;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.SplittableRandom;

/** Immutable empirical service multipliers for one calibrated workload.
 *
 * Sampling is keyed by seed, stable node name and task ID. It has no mutable
 * random stream, so unrelated events cannot change a task's sampled duration.
 * This models marginal variation, not temporal correlation or shared-host load.
 */
public final class ServiceTimeProfile {
    private final String workload;
    private final Integer scale;
    private final double[] samples;
    private final long seed;
    private final boolean absolute;
    private final Map<Integer, Double> taskSeconds;
    private final String calibrationSha256;

    public ServiceTimeProfile(String workload, double[] multipliers, long seed) {
        this(workload, null, multipliers, seed);
    }

    public ServiceTimeProfile(String workload, Integer scale, double[] multipliers, long seed) {
        this(workload, scale, multipliers, seed, false);
    }

    private ServiceTimeProfile(String workload, Integer scale, double[] values,
            long seed, boolean absolute) {
        this(workload, scale, values, seed, absolute, null, null);
    }

    private ServiceTimeProfile(String workload, Integer scale, double[] values,
            long seed, boolean absolute, Map<Integer, Double> taskSeconds,
            String calibrationSha256) {
        if (workload == null || workload.isBlank() || values == null
                || values.length == 0 || values.length > 100_000) {
            throw new IllegalArgumentException("Service profile requires a workload and 1..100000 samples");
        }
        for (double value : values) {
            if (!Double.isFinite(value) || value <= 0.0) {
                throw new IllegalArgumentException("Service multipliers must be finite and positive");
            }
        }
        if (scale != null && scale < 1) {
            throw new IllegalArgumentException("Service profile scale must be positive");
        }
        this.workload = workload;
        this.scale = scale;
        this.samples = values.clone();
        this.seed = seed;
        this.absolute = absolute;
        this.taskSeconds = taskSeconds == null ? null : Map.copyOf(taskSeconds);
        this.calibrationSha256 = calibrationSha256;
    }

    public static ServiceTimeProfile fromJson(JsonObject profile) {
        Set<String> traceAbsolute = Set.of("mode", "workload", "scale", "taskIds",
                "seconds", "calibrationSha256");
        if (profile != null && profile.keySet().equals(traceAbsolute)
                && profile.has("mode") && profile.get("mode").isJsonPrimitive()
                && "TRACE_ABSOLUTE".equals(profile.get("mode").getAsString())) {
            return traceAbsolute(profile);
        }
        Set<String> multiplier = Set.of("mode", "workload", "multipliers", "seed");
        Set<String> scaledMultiplier = Set.of("mode", "workload", "scale", "multipliers", "seed");
        Set<String> absolute = Set.of("mode", "workload", "seconds", "seed");
        Set<String> scaledAbsolute = Set.of("mode", "workload", "scale", "seconds", "seed");
        if (profile == null
                || !(profile.keySet().equals(multiplier)
                    || profile.keySet().equals(scaledMultiplier)
                    || profile.keySet().equals(absolute)
                    || profile.keySet().equals(scaledAbsolute))
                || !profile.get("mode").isJsonPrimitive()
                || !("EMPIRICAL".equals(profile.get("mode").getAsString())
                    || "EMPIRICAL_ABSOLUTE".equals(profile.get("mode").getAsString()))
                || !profile.get("workload").isJsonPrimitive()
                || !profile.getAsJsonPrimitive("workload").isString()
                || !(profile.has("multipliers") ? profile.get("multipliers") : profile.get("seconds")).isJsonArray()) {
            throw new IllegalArgumentException("Invalid empirical service profile fields");
        }
        long seed;
        try {
            if (!profile.get("seed").isJsonPrimitive() || !profile.getAsJsonPrimitive("seed").isNumber()) {
                throw new IllegalArgumentException("Service profile seed must be an integer");
            }
            seed = profile.get("seed").getAsBigDecimal().longValueExact();
        } catch (ArithmeticException exception) {
            throw new IllegalArgumentException("Service profile seed must be an exact 64-bit integer", exception);
        }
        boolean absoluteMode = "EMPIRICAL_ABSOLUTE".equals(profile.get("mode").getAsString());
        if (!absoluteMode && !"EMPIRICAL".equals(profile.get("mode").getAsString())) {
            throw new IllegalArgumentException("Invalid empirical service profile mode");
        }
        if (absoluteMode != profile.has("seconds")) {
            throw new IllegalArgumentException("Absolute service profiles require seconds; multiplier profiles require multipliers");
        }
        String sampleField = absoluteMode ? "seconds" : "multipliers";
        int size = profile.getAsJsonArray(sampleField).size();
        if (size < 1 || size > 100_000) {
            throw new IllegalArgumentException("Service profile requires 1..100000 samples");
        }
        double[] values = new double[size];
        int index = 0;
        for (JsonElement item : profile.getAsJsonArray(sampleField)) {
            if (!item.isJsonPrimitive() || !item.getAsJsonPrimitive().isNumber()) {
                throw new IllegalArgumentException("Service profile samples must be numbers");
            }
            values[index++] = item.getAsDouble();
        }
        Integer scale = null;
        if (profile.has("scale")) {
            try {
                if (!profile.get("scale").isJsonPrimitive()
                        || !profile.getAsJsonPrimitive("scale").isNumber()) {
                    throw new IllegalArgumentException("Service profile scale must be an integer");
                }
                scale = profile.get("scale").getAsBigDecimal().intValueExact();
            } catch (ArithmeticException exception) {
                throw new IllegalArgumentException("Service profile scale must be an integer", exception);
            }
        }
        return new ServiceTimeProfile(
                profile.get("workload").getAsString(), scale, values, seed, absoluteMode);
    }

    private static ServiceTimeProfile traceAbsolute(JsonObject profile) {
        if (!profile.get("workload").isJsonPrimitive()
                || !profile.getAsJsonPrimitive("workload").isString()
                || !profile.get("taskIds").isJsonArray()
                || !profile.get("seconds").isJsonArray()
                || !profile.get("calibrationSha256").isJsonPrimitive()
                || !profile.get("calibrationSha256").getAsString().matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid trace-absolute service profile identity");
        }
        int scale;
        try {
            scale = profile.get("scale").getAsBigDecimal().intValueExact();
        } catch (RuntimeException exception) {
            throw new IllegalArgumentException("Trace-absolute service scale must be an integer", exception);
        }
        int size = profile.getAsJsonArray("taskIds").size();
        if (size < 1 || size > 100_000 || profile.getAsJsonArray("seconds").size() != size) {
            throw new IllegalArgumentException("Trace-absolute service arrays must have equal size 1..100000");
        }
        Map<Integer, Double> values = new HashMap<>();
        double[] validated = new double[size];
        for (int index = 0; index < size; index++) {
            int taskId;
            double seconds;
            try {
                taskId = profile.getAsJsonArray("taskIds").get(index)
                        .getAsBigDecimal().intValueExact();
                seconds = profile.getAsJsonArray("seconds").get(index).getAsDouble();
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException("Trace-absolute service entries must be numeric", exception);
            }
            if (!Double.isFinite(seconds) || seconds <= 0 || values.put(taskId, seconds) != null) {
                throw new IllegalArgumentException("Trace-absolute service requires unique IDs and positive seconds");
            }
            validated[index] = seconds;
        }
        return new ServiceTimeProfile(profile.get("workload").getAsString(), scale,
                validated, 0, true, values, profile.get("calibrationSha256").getAsString());
    }

    public String workload() { return workload; }
    public Integer scale() { return scale; }
    public String key() { return workload + "/" + (scale == null ? "*" : scale); }
    /** Calibration digest of a TRACE_ABSOLUTE profile; null for the other modes. */
    public String calibrationSha256() { return calibrationSha256; }

    public double multiplier(String taskWorkload, int taskScale, String nodeName, int taskId) {
        if (absolute) throw new IllegalStateException("Absolute service profile has no multiplier");
        return sample(taskWorkload, taskScale, nodeName, taskId, 1.0);
    }

    public double duration(String taskWorkload, int taskScale, String nodeName,
            int taskId, double baseSeconds) {
        return sample(taskWorkload, taskScale, nodeName, taskId, baseSeconds);
    }

    private double sample(String taskWorkload, int taskScale, String nodeName,
            int taskId, double fallback) {
        if ((!workload.equals("*") && !workload.equals(taskWorkload))
                || (scale != null && scale != taskScale)) {
            return fallback;
        }
        if (nodeName == null || nodeName.isBlank()) {
            throw new IllegalArgumentException("Empirical service sampling requires a stable node name");
        }
        if (taskSeconds != null) {
            Double duration = taskSeconds.get(taskId);
            if (duration == null) {
                throw new IllegalArgumentException(
                        "Trace-absolute service profile has no duration for task " + taskId);
            }
            return duration;
        }
        long key = seed ^ ((long) nodeName.hashCode() << 32) ^ Integer.toUnsignedLong(taskId);
        double selected = samples[new SplittableRandom(key).nextInt(samples.length)];
        return absolute ? selected : fallback * selected;
    }

    /** Backward-compatible workload-only entry point. */
    public double multiplier(String taskWorkload, String nodeName, int taskId) {
        return multiplier(taskWorkload, scale == null ? 1 : scale, nodeName, taskId);
    }

    /** Backward-compatible workload-only absolute-duration entry point. */
    public double duration(String taskWorkload, String nodeName, int taskId,
            double baseSeconds) {
        return duration(taskWorkload, scale == null ? 1 : scale,
                nodeName, taskId, baseSeconds);
    }
}
