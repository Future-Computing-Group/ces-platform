package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;

/**
 * Structured execution and collector wake profiles introduced in V3. The
 * episode vector contains one shared log-duration effect and one per slot.
 * The lifecycle supplies causal state at the relevant boundary.
 */
final class WorkerStateProfile {
    record Draw(double seconds, String category, int sample) {
    }

    record Execution(double seconds, int vector, double runEffect, double workerEffect, double residual) {
    }

    private record Bin(String id, double lower, double upper, double[] samples) {
    }

    private final long seed;
    private final String episode, hash, workload;
    private final int scale, workers;
    private final double mean;
    private final double activitySlope, activityMaximum, activityTau, postRunSlope;
    private final double[][] vectors;
    private final double[] residuals, firstResiduals, startupWake, firstHandoff;
    private final List<Bin> emptyWake, occupiedWake, fullWake, handoff;

    private WorkerStateProfile(JsonObject o, int workers, boolean overlap) {
        JsonObject base = o;
        JsonObject activity = null;
        if (o.has("activityExecution")) {
            if (!overlap || !o.get("activityExecution").isJsonObject())
                throw new IllegalArgumentException("Activity requires joint dispatch");
            activity = o.getAsJsonObject("activityExecution");
            fields(activity, "schema", "tauSeconds", "maximumIdleSeconds", "slope", "postRunSlope");
            if (!"image-worker-activity/v1".equals(string(activity.get("schema"))))
                throw new IllegalArgumentException("Unknown activity model");
            base = o.deepCopy();
            base.remove("activityExecution");
        }
        activitySlope = activity == null ? 0 : number(activity.get("slope"));
        activityMaximum = activity == null ? 0 : number(activity.get("maximumIdleSeconds"));
        activityTau = activity == null ? .001 : number(activity.get("tauSeconds"));
        postRunSlope = activity == null ? 0 : number(activity.get("postRunSlope"));
        if (activitySlope < 0 || activitySlope > 1 || activityTau != .001 || activityMaximum < 0
                || activityMaximum > 86400 || (activity != null && activityMaximum == 0) || postRunSlope < 0
                || postRunSlope > 4)
            throw new IllegalArgumentException("Invalid activity support");
        if (!overlap)
            fields(base, "seed", "episodeId", "calibrationSha256", "workload", "scale", "meanLogSeconds", "vectors",
                    "residuals", "firstResiduals", "startupWake", "firstHandoff", "emptyWake", "occupiedWake",
                    "fullWake", "handoff");
        if (overlap)
            fields(base, "seed", "episodeId", "calibrationSha256", "workload", "scale", "meanLogSeconds", "vectors",
                    "residuals", "firstResiduals", "startupWake", "emptyWake", "occupiedWake", "fullWake");
        this.workers = workers;
        seed = integer(o.get("seed"));
        if (seed < 0)
            throw new IllegalArgumentException("Negative V3 seed");
        episode = string(o.get("episodeId"));
        hash = string(o.get("calibrationSha256"));
        workload = string(o.get("workload"));
        if (episode.isBlank() || episode.contains("\0") || !hash.matches("[0-9a-f]{64}"))
            throw new IllegalArgumentException("Invalid V3 provenance");
        scale = Math.toIntExact(integer(o.get("scale")));
        if (scale <= 0)
            throw new IllegalArgumentException("Invalid scale");
        mean = number(o.get("meanLogSeconds"));
        JsonArray rows = array(o.get("vectors"));
        vectors = new double[rows.size()][];
        for (int i = 0; i < rows.size(); i++) {
            vectors[i] = numbers(rows.get(i), false);
            if (vectors[i].length != workers + 1)
                throw new IllegalArgumentException("Missing worker effects");
        }
        residuals = numbers(o.get("residuals"), false);
        firstResiduals = numbers(o.get("firstResiduals"), false);
        startupWake = numbers(o.get("startupWake"), true);
        firstHandoff = overlap ? null : numbers(o.get("firstHandoff"), true);
        emptyWake = bins(o.get("emptyWake"));
        occupiedWake = workers == 1 && o.getAsJsonArray("occupiedWake").isEmpty() ? List.of()
                : bins(o.get("occupiedWake"));
        fullWake = bins(o.get("fullWake"));
        handoff = overlap ? null : bins(o.get("handoff"));
        double minResidual = Math.min(Arrays.stream(residuals).min().orElseThrow(),
                Arrays.stream(firstResiduals).min().orElseThrow());
        double maxResidual = Math.max(Arrays.stream(residuals).max().orElseThrow(),
                Arrays.stream(firstResiduals).max().orElseThrow());
        for (double[] vector : vectors)
            for (int w = 0; w < workers; w++) {
                for (double residual : new double[] { minResidual, maxResidual }) {
                    double seconds = Math
                            .exp(mean + vector[0] + vector[w + 1] + residual + activity(false, activityMaximum));
                    if (!Double.isFinite(seconds) || seconds <= 0 || seconds > 86400)
                        throw new IllegalArgumentException("Invalid V3 service support");
                }
            }
    }

    static WorkerStateProfile parse(JsonObject value, int workers) {
        return new WorkerStateProfile(value, workers, false);
    }

    static WorkerStateProfile parse(JsonObject value, int workers, boolean overlap) {
        return new WorkerStateProfile(value, workers, overlap);
    }

    String calibrationHash() {
        return hash;
    }

    String episodeId() {
        return episode;
    }

    // All slots and tasks in the same node episode use the same selected vector.
    int vector(String node) {
        return index("episode", node, 0, 0, vectors.length);
    }

    Execution execution(String node, int slot, int task, String workload, int scale) {
        return execution(node, slot, task, workload, scale, false);
    }

    Execution execution(String node, int slot, int task, String workload, int scale, boolean first) {
        return execution(node, slot, task, workload, scale, first, 0.);
    }

    // Each node selects a joint run/slot vector. Individual tasks draw a residual
    // from the first-use or later pool, then convert the log duration to seconds.
    Execution execution(String node, int slot, int task, String workload, int scale, boolean first, double idle) {
        if (slot < 0 || slot >= workers || !this.workload.equals(workload) || this.scale != scale)
            throw new IllegalArgumentException("V3 execution outside calibration stratum");
        int v = vector(node);
        double[] pool = first ? firstResiduals : residuals;
        double residual = pool[index(first ? "first-residual" : "residual", node, slot, task, pool.length)];
        double[] effects = vectors[v];
        return new Execution(Math.exp(mean + effects[0] + effects[slot + 1] + residual + activity(first, idle)), v,
                effects[0], effects[slot + 1], residual);
    }

    // Optional later-task execution effect, bounded by the configured idle support.
    double activity(boolean first, double idle) {
        if (first)
            return 0.;
        if (!Double.isFinite(idle) || idle < 0)
            throw new IllegalArgumentException("Invalid execution activity age");
        return activitySlope * Math.log1p(Math.min(idle, activityMaximum) / activityTau);
    }

    // Optional post-delay multiplier linked to the shared episode effect.
    double postMultiplier(String node) {
        double factor = Math.exp(postRunSlope * vectors[vector(node)][0]);
        if (!Double.isFinite(factor) || factor <= 0)
            throw new IllegalArgumentException("Invalid post activity factor");
        return factor;
    }

    // Startup has its own law. Later wakes use the empty, partial or full pool at
    // arrival.
    Draw wake(String node, int task, boolean startup, double age, int occupied) {
        if (occupied < 0 || occupied > workers)
            throw new IllegalArgumentException("Invalid occupancy");
        return startup ? draw(startupWake, "startup", "wake", node, 0, task)
                : lookup(occupied == 0 ? emptyWake : occupied == workers ? fullWake : occupiedWake, age,
                        "wake-" + (occupied == 0 ? "empty" : occupied == workers ? "full" : "partial"), node, 0, task);
    }

    // Legacy post-send preparation. V6 obtains preparation from its joint tuple.
    Draw handoff(String node, int slot, int task, boolean first, double age) {
        if (firstHandoff == null)
            throw new IllegalStateException("V6 cannot draw a legacy handoff");
        if (slot < 0 || slot >= workers)
            throw new IllegalArgumentException("Invalid slot");
        return first ? draw(firstHandoff, "first", "handoff", node, slot, task)
                : lookup(handoff, age, "handoff", node, slot, task);
    }

    private Draw lookup(List<Bin> bins, double age, String kind, String node, int slot, int task) {
        if (!Double.isFinite(age) || age < 0)
            throw new IllegalArgumentException("Invalid idle history");
        for (int i = 0; i < bins.size(); i++) {
            Bin b = bins.get(i);
            if (age >= b.lower() && (age < b.upper() || (i == bins.size() - 1 && age == b.upper())))
                return draw(b.samples(), b.id(), kind, node, slot, task);
        }
        throw new IllegalArgumentException("V3 unsupported " + kind + " idle age: " + age);
    }

    private Draw draw(double[] values, String category, String kind, String node, int slot, int task) {
        int i = index(kind + ":" + category, node, slot, task, values.length);
        return new Draw(values[i], category, i);
    }

    private int index(String component, String node, int slot, int task, int size) {
        if (node.contains("\0"))
            throw new IllegalArgumentException("Invalid node identity");
        String key = "V3\0" + seed + "\0" + episode + "\0" + component + "\0" + node + "\0" + slot + "\0" + task;
        try {
            return (int) Math.floorMod(ByteBuffer
                    .wrap(MessageDigest.getInstance("SHA-256").digest(key.getBytes(StandardCharsets.UTF_8))).getLong(),
                    (long) size);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static List<Bin> bins(JsonElement element) {
        List<Bin> result = new ArrayList<>();
        Set<String> ids = new HashSet<>();
        for (JsonElement item : array(element)) {
            if (!item.isJsonObject())
                throw new IllegalArgumentException("Idle bin must be an object");
            JsonObject b = item.getAsJsonObject();
            fields(b, "id", "lowerSeconds", "upperSeconds", "seconds");
            String id = string(b.get("id"));
            double lower = number(b.get("lowerSeconds")), upper = number(b.get("upperSeconds"));
            if (id.isBlank() || id.contains("\0") || !ids.add(id) || lower < 0 || upper <= lower || upper > 86400
                    || (!result.isEmpty() && lower != result.get(result.size() - 1).upper()))
                throw new IllegalArgumentException("Invalid or discontinuous idle support");
            result.add(new Bin(id, lower, upper, numbers(b.get("seconds"), true)));
        }
        return List.copyOf(result);
    }

    private static JsonArray array(JsonElement e) {
        if (e == null || !e.isJsonArray() || e.getAsJsonArray().isEmpty() || e.getAsJsonArray().size() > 100000)
            throw new IllegalArgumentException("Nonempty bounded array required");
        return e.getAsJsonArray();
    }

    private static double[] numbers(JsonElement e, boolean duration) {
        JsonArray a = array(e);
        double[] v = new double[a.size()];
        for (int i = 0; i < v.length; i++) {
            v[i] = number(a.get(i));
            if (duration && (v[i] < 0 || v[i] > 86400))
                throw new IllegalArgumentException("Invalid control duration");
        }
        return v;
    }

    private static double number(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber())
            throw new IllegalArgumentException("Numeric field required");
        double x = e.getAsDouble();
        if (!Double.isFinite(x))
            throw new IllegalArgumentException("Finite number required");
        return x;
    }

    private static long integer(JsonElement e) {
        number(e);
        try {
            return e.getAsBigDecimal().longValueExact();
        } catch (ArithmeticException ex) {
            throw new IllegalArgumentException("Integer required", ex);
        }
    }

    private static String string(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isString())
            throw new IllegalArgumentException("String required");
        return e.getAsString();
    }

    private static void fields(JsonObject o, String... names) {
        if (!o.keySet().equals(Set.of(names)))
            throw new IllegalArgumentException("V3 fields must match exactly");
    }
}
