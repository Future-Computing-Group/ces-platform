package fi.oulu.fcg.ces.extensions.execution;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.SplittableRandom;

/** Calibrated startup and non-CPU delay for one workload and input size. */
public final class NonCpuDelayProfile {
    public record Delay(double cpuMultiplier, double startupSeconds, double runtimeSeconds) {
        public Delay {
            if (!Double.isFinite(cpuMultiplier) || cpuMultiplier <= 0
                    || !Double.isFinite(startupSeconds) || startupSeconds < 0
                    || !Double.isFinite(runtimeSeconds) || runtimeSeconds < 0) {
                throw new IllegalArgumentException("Execution overhead must be finite and nonnegative");
            }
        }
        public Delay(double startupSeconds, double runtimeSeconds) {
            this(1.0, startupSeconds, runtimeSeconds);
        }
        public double totalSeconds() { return startupSeconds + runtimeSeconds; }
    }

    private record StateBin(int activeWorkers, boolean queued, int pressureBand,
                            double[] runtimeSeconds) {}
    private record JointSample(int activeWorkers, boolean queued, int pressureBand,
                               double cpuMultiplier, double startupSeconds,
                               double runtimeSeconds) {}
    private record StateKey(int activeWorkers, boolean queued, int pressureBand) {}

    private final String workload;
    private final int scale;
    private final double[] cpuMultipliers;
    private final double[] startupSeconds;
    private final double[] fallbackRuntimeSeconds;
    private final List<StateBin> stateBins;
    private final long seed;
    private final String calibrationSha256;
    private final List<JointSample> jointSamples;
    private final List<Integer> allJointIndices;
    private final Map<StateKey, List<Integer>> jointIndicesByState;
    private final double transitionPersistence;
    private final Map<String, Integer> previousSampleByNode = new HashMap<>();
    private final Map<String, SplittableRandom> randomByNode = new HashMap<>();

    public NonCpuDelayProfile(String workload, int scale, double[] seconds, long seed,
            String calibrationSha256) {
        this(workload, scale, filled(seconds, 1.0), filled(seconds, 0.0),
                samples(seconds, "Non-CPU delays"), List.of(), List.of(), 0.0,
                seed, calibrationSha256);
    }

    // Unit CPU multipliers and zero startup, one per runtime sample, so the
    // draw index ranges over the whole runtime bank.
    private static double[] filled(double[] seconds, double value) {
        double[] result = new double[samples(seconds, "Non-CPU delays").length];
        Arrays.fill(result, value);
        return result;
    }

    private NonCpuDelayProfile(String workload, int scale, double[] cpuValues,
            double[] startup, double[] fallbackRuntime,
            List<StateBin> bins, List<JointSample> joint, double persistence,
            long seed, String calibrationSha256) {
        if (workload == null || workload.isBlank() || scale < 1
                || calibrationSha256 == null || !calibrationSha256.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("Invalid measured execution-overhead profile");
        }
        this.workload = workload;
        this.scale = scale;
        this.cpuMultipliers = samples(cpuValues, "CPU multipliers");
        for (double multiplier : cpuMultipliers) {
            if (multiplier <= 0) {
                throw new IllegalArgumentException("CPU multipliers must be positive");
            }
        }
        this.startupSeconds = samples(startup, "Startup overhead");
        if (!bins.isEmpty() && (cpuMultipliers.length != startupSeconds.length
                || cpuMultipliers.length != fallbackRuntime.length)) {
            throw new IllegalArgumentException("Joint execution samples must have equal lengths");
        }
        this.fallbackRuntimeSeconds = samples(fallbackRuntime, "Runtime overhead");
        this.stateBins = List.copyOf(bins);
        if (!Double.isFinite(persistence) || persistence < 0 || persistence >= 1) {
            throw new IllegalArgumentException("Transition persistence must be in [0,1)");
        }
        this.jointSamples = List.copyOf(joint);
        List<Integer> all = new ArrayList<>(joint.size());
        Map<StateKey, List<Integer>> byState = new HashMap<>();
        for (int i = 0; i < joint.size(); i++) {
            all.add(i);
            JointSample sample = joint.get(i);
            byState.computeIfAbsent(new StateKey(sample.activeWorkers, sample.queued,
                    sample.pressureBand), ignored -> new ArrayList<>()).add(i);
        }
        this.allJointIndices = List.copyOf(all);
        byState.replaceAll((ignored, indices) -> List.copyOf(indices));
        this.jointIndicesByState = Map.copyOf(byState);
        this.transitionPersistence = persistence;
        this.seed = seed;
        this.calibrationSha256 = calibrationSha256;
    }

    private static double[] samples(double[] values, String label) {
        if (values == null || values.length < 1 || values.length > 100_000) {
            throw new IllegalArgumentException(label + " requires 1..100000 samples");
        }
        for (double value : values) {
            if (!Double.isFinite(value) || value < 0) {
                throw new IllegalArgumentException(label + " must be finite and nonnegative");
            }
        }
        return values.clone();
    }

    private static double[] array(JsonObject value, String field) {
        JsonArray source = value.getAsJsonArray(field);
        if (source == null) throw new IllegalArgumentException(field + " is required");
        double[] result = new double[source.size()];
        int index = 0;
        for (JsonElement sample : source) {
            if (!sample.isJsonPrimitive() || !sample.getAsJsonPrimitive().isNumber()) {
                throw new IllegalArgumentException(field + " must contain numbers");
            }
            result[index++] = sample.getAsDouble();
        }
        return samples(result, field);
    }

    public static NonCpuDelayProfile fromJson(JsonObject value) {
        Set<String> fixed = Set.of("workload", "scale", "seconds", "calibrationSha256");
        Set<String> empirical = Set.of("mode", "workload", "scale", "seconds", "seed",
                "calibrationSha256");
        Set<String> conditioned = Set.of("mode", "workload", "scale", "seed",
                "calibrationSha256", "cpuMultipliers", "startupSeconds",
                "fallbackRuntimeSeconds", "stateBins");
        Set<String> markov = Set.of("mode", "workload", "scale", "seed",
                "calibrationSha256", "transitionPersistence", "jointSamples");
        if (!value.keySet().equals(fixed) && !value.keySet().equals(empirical)
                && !value.keySet().equals(conditioned) && !value.keySet().equals(markov)) {
            throw new IllegalArgumentException("Invalid non-CPU delay profile fields");
        }
        int scale = value.get("scale").getAsBigDecimal().intValueExact();
        String workload = value.get("workload").getAsString();
        String sha = value.get("calibrationSha256").getAsString();
        if (value.keySet().equals(fixed)) {
            return new NonCpuDelayProfile(workload, scale,
                    new double[] { value.get("seconds").getAsDouble() }, 0, sha);
        }
        long seed = value.get("seed").getAsBigDecimal().longValueExact();
        String mode = value.get("mode").getAsString();
        if (value.keySet().equals(empirical)) {
            if (!"EMPIRICAL".equals(mode) || !value.get("seconds").isJsonArray()) {
                throw new IllegalArgumentException("Invalid empirical non-CPU delay profile");
            }
            return new NonCpuDelayProfile(workload, scale, array(value, "seconds"), seed, sha);
        }
        if (value.keySet().equals(markov)) {
            if (!"STATE_CONDITIONED_JOINT_MARKOV".equals(mode)
                    || !value.get("jointSamples").isJsonArray()) {
                throw new IllegalArgumentException("Invalid joint Markov delay profile");
            }
            List<JointSample> joint = new ArrayList<>();
            for (JsonElement element : value.getAsJsonArray("jointSamples")) {
                if (!element.isJsonObject()) {
                    throw new IllegalArgumentException("Joint execution sample must be an object");
                }
                JsonObject sample = element.getAsJsonObject();
                if (!sample.keySet().equals(Set.of("activeWorkers", "queued", "pressureBand",
                        "cpuMultiplier", "startupSeconds", "runtimeSeconds"))) {
                    throw new IllegalArgumentException("Invalid joint execution sample fields");
                }
                int active = sample.get("activeWorkers").getAsBigDecimal().intValueExact();
                int pressure = sample.get("pressureBand").getAsBigDecimal().intValueExact();
                JointSample observation = new JointSample(active,
                        sample.get("queued").getAsBoolean(), pressure,
                        sample.get("cpuMultiplier").getAsDouble(),
                        sample.get("startupSeconds").getAsDouble(),
                        sample.get("runtimeSeconds").getAsDouble());
                if (active < 0 || pressure < 0 || pressure > 2
                        || !Double.isFinite(observation.cpuMultiplier)
                        || observation.cpuMultiplier <= 0
                        || !Double.isFinite(observation.startupSeconds)
                        || observation.startupSeconds < 0
                        || !Double.isFinite(observation.runtimeSeconds)
                        || observation.runtimeSeconds < 0) {
                    throw new IllegalArgumentException("Invalid joint execution sample value");
                }
                joint.add(observation);
            }
            if (joint.isEmpty() || joint.size() > 100_000) {
                throw new IllegalArgumentException("Joint Markov delay needs 1..100000 samples");
            }
            return new NonCpuDelayProfile(workload, scale, new double[] { 1.0 },
                    new double[] { 0.0 }, new double[] { 0.0 }, List.of(), joint,
                    value.get("transitionPersistence").getAsDouble(), seed, sha);
        }
        if (!"STATE_CONDITIONED_EMPIRICAL".equals(mode)
                || !value.get("stateBins").isJsonArray()) {
            throw new IllegalArgumentException("Invalid state-conditioned delay profile");
        }
        List<StateBin> bins = new ArrayList<>();
        for (JsonElement element : value.getAsJsonArray("stateBins")) {
            if (!element.isJsonObject()) throw new IllegalArgumentException("State bin must be an object");
            JsonObject bin = element.getAsJsonObject();
            if (!bin.keySet().equals(Set.of("activeWorkers", "queued", "pressureBand",
                    "runtimeSeconds"))) throw new IllegalArgumentException("Invalid state-bin fields");
            int active = bin.get("activeWorkers").getAsBigDecimal().intValueExact();
            int pressure = bin.get("pressureBand").getAsBigDecimal().intValueExact();
            if (active < 0 || pressure < 0 || pressure > 2) {
                throw new IllegalArgumentException("Invalid state-bin condition");
            }
            bins.add(new StateBin(active, bin.get("queued").getAsBoolean(), pressure,
                    array(bin, "runtimeSeconds")));
        }
        if (bins.isEmpty() || bins.size() > 128) {
            throw new IllegalArgumentException("State-conditioned delay needs 1..128 bins");
        }
        return new NonCpuDelayProfile(workload, scale,
                array(value, "cpuMultipliers"), array(value, "startupSeconds"),
                array(value, "fallbackRuntimeSeconds"), bins, List.of(), 0.0, seed, sha);
    }

    public String workload() { return workload; }
    public int scale() { return scale; }
    public String calibrationSha256() { return calibrationSha256; }

    private int index(int length, int taskId, String nodeName, long salt) {
        if (nodeName == null || nodeName.isBlank()) {
            throw new IllegalArgumentException("Delay sampling requires a stable node name");
        }
        long key = seed ^ salt ^ ((long) nodeName.hashCode() << 32)
                ^ Integer.toUnsignedLong(taskId);
        return new SplittableRandom(key).nextInt(length);
    }

    private static int pressureBand(double recentPressure) {
        if (!Double.isFinite(recentPressure) || recentPressure < 0) {
            throw new IllegalArgumentException("Recent queue pressure must be finite and nonnegative");
        }
        if (recentPressure < 0.5) return 0;
        return recentPressure < 1.0 ? 1 : 2;
    }

    public synchronized Delay sample(String taskWorkload, int taskScale, int taskId, String nodeName,
            double cpuSeconds, int activeWorkers, boolean queued, double recentPressure) {
        if (!workload.equals(taskWorkload) || scale != taskScale) return new Delay(0, 0);
        if (nodeName == null || nodeName.isBlank()) {
            throw new IllegalArgumentException("Delay sampling requires a stable node name");
        }
        if (!jointSamples.isEmpty()) {
            int band = pressureBand(recentPressure);
            StateKey state = new StateKey(activeWorkers, queued, band);
            List<Integer> exactState = jointIndicesByState.get(state);
            boolean usingFallback = exactState == null;
            List<Integer> eligible = usingFallback ? allJointIndices : exactState;
            SplittableRandom random = randomByNode.computeIfAbsent(nodeName, name ->
                    new SplittableRandom(seed ^ ((long) name.hashCode() << 32)));
            Integer previous = previousSampleByNode.get(nodeName);
            int selected;
            JointSample previousSample = previous == null ? null : jointSamples.get(previous);
            boolean previousEligible = previousSample != null
                    && (usingFallback || state.equals(new StateKey(
                        previousSample.activeWorkers, previousSample.queued, previousSample.pressureBand)));
            if (previousEligible
                    && random.nextDouble() < transitionPersistence) selected = previous;
            else selected = eligible.get(random.nextInt(eligible.size()));
            previousSampleByNode.put(nodeName, selected);
            JointSample sample = jointSamples.get(selected);
            return new Delay(sample.cpuMultiplier, sample.startupSeconds, sample.runtimeSeconds);
        }
        double[] runtime = fallbackRuntimeSeconds;
        int band = pressureBand(recentPressure);
        for (StateBin candidate : stateBins) {
            if (candidate.activeWorkers == activeWorkers && candidate.queued == queued
                    && candidate.pressureBand == band) {
                runtime = candidate.runtimeSeconds;
                break;
            }
        }
        int jointIndex = index(cpuMultipliers.length, taskId, nodeName, 0);
        double runtimeValue = runtime == fallbackRuntimeSeconds
                ? runtime[jointIndex]
                : runtime[index(runtime.length, taskId, nodeName, 0x72B39L)];
        return new Delay(cpuMultipliers[jointIndex], startupSeconds[jointIndex], runtimeValue);
    }

    /** Compatibility accessor for fixed and marginal empirical profiles. */
    public double delay(String taskWorkload, int taskScale, int taskId, String nodeName) {
        return sample(taskWorkload, taskScale, taskId, nodeName,
                Double.POSITIVE_INFINITY, 0, false, 0).totalSeconds();
    }
}
