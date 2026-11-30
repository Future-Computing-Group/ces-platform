package fi.oulu.fcg.ces.extensions.execution;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.SplittableRandom;

/** Deterministic empirical delay between FIFO selection and worker execution.
 *
 * The delay keeps one worker slot unavailable, contributes to queue wait, and
 * is deliberately excluded from worker service time. Samples may be selected
 * by whether the task waited in FIFO and by recent queue-pressure band.
 */
public final class WorkerTurnoverDelayProfile {
    private record StateBin(boolean queued, int pressureBand, double[] seconds) {}
    private record JointSample(double dispatcherWakeSeconds, double dequeueToSubmitSeconds,
            double processPoolHandoffSeconds, double workerPreludeSeconds) {
        private JointSample {
            if (!Double.isFinite(dispatcherWakeSeconds) || dispatcherWakeSeconds < 0
                    || !Double.isFinite(dequeueToSubmitSeconds) || dequeueToSubmitSeconds < 0
                    || !Double.isFinite(processPoolHandoffSeconds) || processPoolHandoffSeconds < 0
                    || !Double.isFinite(workerPreludeSeconds) || workerPreludeSeconds < 0) {
                throw new IllegalArgumentException(
                        "Joint turnover components must be finite and nonnegative");
            }
        }
        private double totalSeconds() {
            double total = dispatcherWakeSeconds + dequeueToSubmitSeconds
                    + processPoolHandoffSeconds + workerPreludeSeconds;
            if (!Double.isFinite(total)) {
                throw new IllegalArgumentException("Joint turnover sum must be finite");
            }
            return total;
        }
    }
    private record JointStateBin(boolean queued, JointSample[] samples) {}

    private final String workload;
    private final int scale;
    private final long seed;
    private final String calibrationSha256;
    private final double[] fallbackSeconds;
    private final List<StateBin> stateBins;
    private final JointSample[] jointFallbackSamples;
    private final List<JointStateBin> jointStateBins;
    private final Map<Integer, Double> taskSeconds;

    private WorkerTurnoverDelayProfile(String workload, int scale, long seed,
            String calibrationSha256, double[] fallbackSeconds, List<StateBin> stateBins) {
        this(workload, scale, seed, calibrationSha256, fallbackSeconds, stateBins, null);
    }

    private WorkerTurnoverDelayProfile(String workload, int scale, long seed,
            String calibrationSha256, double[] fallbackSeconds, List<StateBin> stateBins,
            Map<Integer, Double> taskSeconds) {
        if (workload == null || workload.isBlank() || scale < 1
                || calibrationSha256 == null
                || !calibrationSha256.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid worker-turnover profile identity");
        }
        this.workload = workload;
        this.scale = scale;
        this.seed = seed;
        this.calibrationSha256 = calibrationSha256;
        this.fallbackSeconds = samples(fallbackSeconds);
        this.stateBins = List.copyOf(stateBins);
        this.jointFallbackSamples = null;
        this.jointStateBins = List.of();
        this.taskSeconds = taskSeconds == null ? null : Map.copyOf(taskSeconds);
    }

    private WorkerTurnoverDelayProfile(String workload, int scale, long seed,
            String calibrationSha256, JointSample[] fallbackSamples,
            List<JointStateBin> stateBins) {
        if (workload == null || workload.isBlank() || scale < 1
                || calibrationSha256 == null
                || !calibrationSha256.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid worker-turnover profile identity");
        }
        this.workload = workload;
        this.scale = scale;
        this.seed = seed;
        this.calibrationSha256 = calibrationSha256;
        this.fallbackSeconds = new double[] {0};
        this.stateBins = List.of();
        this.taskSeconds = null;
        this.jointFallbackSamples = jointSamples(fallbackSamples);
        this.jointStateBins = List.copyOf(stateBins);
    }

    private static double[] samples(double[] values) {
        if (values == null || values.length < 1 || values.length > 100_000) {
            throw new IllegalArgumentException("Turnover profile needs 1..100000 samples");
        }
        for (double value : values) {
            if (!Double.isFinite(value) || value < 0) {
                throw new IllegalArgumentException("Turnover samples must be finite and nonnegative");
            }
        }
        return values.clone();
    }

    private static double[] array(JsonObject owner, String field) {
        if (!owner.has(field) || !owner.get(field).isJsonArray()) {
            throw new IllegalArgumentException(field + " must be an array");
        }
        double[] values = new double[owner.getAsJsonArray(field).size()];
        int index = 0;
        for (JsonElement element : owner.getAsJsonArray(field)) {
            if (!element.isJsonPrimitive() || !element.getAsJsonPrimitive().isNumber()) {
                throw new IllegalArgumentException(field + " must contain numbers");
            }
            values[index++] = element.getAsDouble();
        }
        return samples(values);
    }

    private static JointSample[] jointSamples(JointSample[] values) {
        if (values == null || values.length < 1 || values.length > 100_000) {
            throw new IllegalArgumentException("Joint turnover profile needs 1..100000 samples");
        }
        return values.clone();
    }

    private static JointSample[] jointArray(JsonObject owner, String field) {
        if (!owner.has(field) || !owner.get(field).isJsonArray()) {
            throw new IllegalArgumentException(field + " must be an array");
        }
        JointSample[] values = new JointSample[owner.getAsJsonArray(field).size()];
        int index = 0;
        Set<String> fields = Set.of("dispatcherWakeSeconds", "dequeueToSubmitSeconds",
                "processPoolHandoffSeconds", "workerPreludeSeconds");
        for (JsonElement element : owner.getAsJsonArray(field)) {
            if (!element.isJsonObject() || !element.getAsJsonObject().keySet().equals(fields)) {
                throw new IllegalArgumentException("Invalid joint turnover sample fields");
            }
            JsonObject sample = element.getAsJsonObject();
            try {
                values[index++] = new JointSample(
                        sample.get("dispatcherWakeSeconds").getAsDouble(),
                        sample.get("dequeueToSubmitSeconds").getAsDouble(),
                        sample.get("processPoolHandoffSeconds").getAsDouble(),
                        sample.get("workerPreludeSeconds").getAsDouble());
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException("Joint turnover components must be numeric",
                        exception);
            }
        }
        return jointSamples(values);
    }

    public static WorkerTurnoverDelayProfile fromJson(JsonObject value) {
        Set<String> traceFields = Set.of("mode", "workload", "scale", "taskIds",
                "seconds", "calibrationSha256");
        if (value != null && value.keySet().equals(traceFields)
                && value.has("mode") && value.get("mode").isJsonPrimitive()
                && "TRACE_ORDERED".equals(value.get("mode").getAsString())) {
            return traceOrdered(value);
        }
        Set<String> jointFields = Set.of("mode", "workload", "scale", "seed",
                "calibrationSha256", "fallbackSamples", "stateBins");
        if (value != null && value.keySet().equals(jointFields)
                && value.has("mode") && value.get("mode").isJsonPrimitive()
                && "OBSERVED_QUEUE_JOINT_EMPIRICAL".equals(
                        value.get("mode").getAsString())) {
            return observedQueueJoint(value);
        }
        Set<String> fields = Set.of("mode", "workload", "scale", "seed",
                "calibrationSha256", "fallbackSeconds", "stateBins");
        if (value == null || !value.keySet().equals(fields)
                || !"STATE_CONDITIONED_EMPIRICAL".equals(value.get("mode").getAsString())) {
            throw new IllegalArgumentException("Invalid worker-turnover profile fields");
        }
        long seed;
        int scale;
        try {
            seed = value.get("seed").getAsBigDecimal().longValueExact();
            scale = value.get("scale").getAsBigDecimal().intValueExact();
        } catch (RuntimeException exception) {
            throw new IllegalArgumentException("Turnover seed and scale must be exact integers", exception);
        }
        if (!value.get("stateBins").isJsonArray()) {
            throw new IllegalArgumentException("stateBins must be an array");
        }
        List<StateBin> bins = new ArrayList<>();
        for (JsonElement element : value.getAsJsonArray("stateBins")) {
            if (!element.isJsonObject()) throw new IllegalArgumentException("Turnover bin must be an object");
            JsonObject bin = element.getAsJsonObject();
            if (!bin.keySet().equals(Set.of("queued", "pressureBand", "seconds"))) {
                throw new IllegalArgumentException("Invalid turnover-bin fields");
            }
            int pressure;
            try {
                pressure = bin.get("pressureBand").getAsBigDecimal().intValueExact();
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException("Turnover pressure band must be an integer", exception);
            }
            if (pressure < 0 || pressure > 2 || !bin.get("queued").isJsonPrimitive()
                    || !bin.getAsJsonPrimitive("queued").isBoolean()) {
                throw new IllegalArgumentException("Invalid turnover-bin state");
            }
            bins.add(new StateBin(bin.get("queued").getAsBoolean(), pressure,
                    array(bin, "seconds")));
        }
        if (bins.size() > 6) throw new IllegalArgumentException("Turnover profile has duplicate/excess states");
        long distinct = bins.stream().map(bin -> bin.queued + ":" + bin.pressureBand).distinct().count();
        if (distinct != bins.size()) throw new IllegalArgumentException("Duplicate turnover state bin");
        return new WorkerTurnoverDelayProfile(
                value.get("workload").getAsString(), scale, seed,
                value.get("calibrationSha256").getAsString(),
                array(value, "fallbackSeconds"), bins);
    }

    private static WorkerTurnoverDelayProfile observedQueueJoint(JsonObject value) {
        long seed;
        int scale;
        try {
            seed = value.get("seed").getAsBigDecimal().longValueExact();
            scale = value.get("scale").getAsBigDecimal().intValueExact();
        } catch (RuntimeException exception) {
            throw new IllegalArgumentException("Turnover seed and scale must be exact integers",
                    exception);
        }
        if (!value.get("stateBins").isJsonArray()) {
            throw new IllegalArgumentException("stateBins must be an array");
        }
        List<JointStateBin> bins = new ArrayList<>();
        for (JsonElement element : value.getAsJsonArray("stateBins")) {
            if (!element.isJsonObject()) {
                throw new IllegalArgumentException("Joint turnover bin must be an object");
            }
            JsonObject bin = element.getAsJsonObject();
            if (!bin.keySet().equals(Set.of("queued", "samples"))
                    || !bin.get("queued").isJsonPrimitive()
                    || !bin.getAsJsonPrimitive("queued").isBoolean()) {
                throw new IllegalArgumentException("Invalid joint turnover-bin fields");
            }
            bins.add(new JointStateBin(bin.get("queued").getAsBoolean(),
                    jointArray(bin, "samples")));
        }
        if (bins.size() > 2 || bins.stream().map(JointStateBin::queued).distinct().count()
                != bins.size()) {
            throw new IllegalArgumentException("Duplicate/excess observed queue-state bins");
        }
        return new WorkerTurnoverDelayProfile(value.get("workload").getAsString(), scale,
                seed, value.get("calibrationSha256").getAsString(),
                jointArray(value, "fallbackSamples"), bins);
    }

    private static WorkerTurnoverDelayProfile traceOrdered(JsonObject value) {
        int scale;
        try {
            scale = value.get("scale").getAsBigDecimal().intValueExact();
        } catch (RuntimeException exception) {
            throw new IllegalArgumentException("Trace-ordered turnover scale must be an integer", exception);
        }
        if (!value.get("workload").isJsonPrimitive()
                || !value.getAsJsonPrimitive("workload").isString()
                || !value.get("taskIds").isJsonArray() || !value.get("seconds").isJsonArray()) {
            throw new IllegalArgumentException("Invalid trace-ordered turnover profile");
        }
        int size = value.getAsJsonArray("taskIds").size();
        if (size < 1 || size > 100_000 || value.getAsJsonArray("seconds").size() != size) {
            throw new IllegalArgumentException("Trace-ordered turnover arrays must have equal size 1..100000");
        }
        Map<Integer, Double> taskSeconds = new HashMap<>();
        double[] validated = new double[size];
        for (int index = 0; index < size; index++) {
            int taskId;
            double seconds;
            try {
                taskId = value.getAsJsonArray("taskIds").get(index)
                        .getAsBigDecimal().intValueExact();
                seconds = value.getAsJsonArray("seconds").get(index).getAsDouble();
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException("Trace-ordered turnover entries must be numeric", exception);
            }
            if (!Double.isFinite(seconds) || seconds < 0 || taskSeconds.put(taskId, seconds) != null) {
                throw new IllegalArgumentException("Trace-ordered turnover requires unique IDs and nonnegative seconds");
            }
            validated[index] = seconds;
        }
        String sha = value.get("calibrationSha256").getAsString();
        return new WorkerTurnoverDelayProfile(value.get("workload").getAsString(), scale,
                0, sha, validated, List.of(), taskSeconds);
    }

    private static int pressureBand(double pressure) {
        if (!Double.isFinite(pressure) || pressure < 0) {
            throw new IllegalArgumentException("Queue pressure must be finite and nonnegative");
        }
        if (pressure < .5) return 0;
        return pressure < 1 ? 1 : 2;
    }

    // Earlier single-worker replay path. The serial collector modes supply their own
    // dispatch and release boundaries. Trace-ordered replay requires an exact task match.
    // This profile supplies a dispatch-side delay for the separate turnover model.
    // The V6 lifecycle samples its overlapping send and preparation intervals separately.
    public double sample(String taskWorkload, int taskScale, int taskId, String nodeName,
            boolean queued, double recentPressure) {
        if (!workload.equals(taskWorkload) || scale != taskScale) return 0;
        if (nodeName == null || nodeName.isBlank()) {
            throw new IllegalArgumentException("Turnover sampling requires a stable node name");
        }
        if (taskSeconds != null) {
            Double delay = taskSeconds.get(taskId);
            if (delay == null) {
                throw new IllegalArgumentException(
                        "Trace-ordered turnover profile has no delay for task " + taskId);
            }
            return delay;
        }
        if (jointFallbackSamples != null) {
            JointSample[] eligible = jointFallbackSamples;
            for (JointStateBin bin : jointStateBins) {
                if (bin.queued == queued) {
                    eligible = bin.samples;
                    break;
                }
            }
            long key = seed ^ 0xBB67AE8584CAA73BL ^ ((long) nodeName.hashCode() << 32)
                    ^ Integer.toUnsignedLong(taskId) ^ (queued ? 1L : 0L);
            return eligible[new SplittableRandom(key).nextInt(eligible.length)].totalSeconds();
        }
        int band = pressureBand(recentPressure);
        double[] eligible = fallbackSeconds;
        for (StateBin bin : stateBins) {
            if (bin.queued == queued && bin.pressureBand == band) {
                eligible = bin.seconds;
                break;
            }
        }
        long key = seed ^ 0x6A09E667F3BCC909L ^ ((long) nodeName.hashCode() << 32)
                ^ Integer.toUnsignedLong(taskId) ^ ((long) band << 8) ^ (queued ? 1L : 0L);
        return eligible[new SplittableRandom(key).nextInt(eligible.length)];
    }

    public String workload() { return workload; }
    public int scale() { return scale; }
    public String calibrationSha256() { return calibrationSha256; }
}
