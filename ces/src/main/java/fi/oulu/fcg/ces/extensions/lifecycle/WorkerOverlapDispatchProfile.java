package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;

/**
 * V6 dispatch profile. Each measured row holds the controller send duration,
 * command receipt offset and worker preparation together. Offsets are relative
 * to send start. Worker start can precede controller return while every
 * scheduled duration is nonnegative.
 */
final class WorkerOverlapDispatchProfile {
    record Draw(double send, double receipt, double preparation, String category, int sample, String applicability,
            double distance) {
        double start() {
            return receipt + preparation;
        }
    }

    private record Bounds(double lower, double upper, boolean inclusive) {
        boolean contains(double x) {
            return Double.isFinite(x) && x >= lower && (x < upper || inclusive && x == upper);
        }
    }

    private record Group(String id, boolean firstCollector, boolean firstWorker, Bounds sendAge, Bounds idle,
            double[][] samples) {
    }

    private final List<Group> groups = new ArrayList<>();
    private final Map<Integer, WorkerControlDelay> batches = new HashMap<>();
    private final WorkerControlDelay between;
    private final long seed;
    private final String episode;
    private final boolean bounded;
    private final boolean saturated;

    private WorkerOverlapDispatchProfile(JsonObject o, int workers) {
        if (o == null)
            throw new IllegalArgumentException("V6 profile required");
        saturated = string(o.get("schema")).equals("ces-worker-overlap-dispatch/v3");
        bounded = saturated || string(o.get("schema")).equals("ces-worker-overlap-dispatch/v2");
        if (!o.keySet()
                .equals(bounded
                        ? Set.of("schema", "seed", "episodeId", "groups", "batchSetup", "betweenSends",
                                "boundedExtrapolation")
                        : Set.of("schema", "seed", "episodeId", "groups", "batchSetup", "betweenSends"))
                || !bounded && !string(o.get("schema")).equals("ces-worker-overlap-dispatch/v1"))
            throw new IllegalArgumentException("V6 profile fields/schema mismatch");
        if (bounded) {
            JsonObject p = o.getAsJsonObject("boundedExtrapolation");
            if (saturated) {
                if (!p.keySet().equals(Set.of("mode","absoluteMaximumAgeSeconds","distance","contextRule","tieBreak","durationRule"))
                    || !string(p.get("mode")).equals("SATURATING_NEAREST_REGION")
                    || seconds(p.get("absoluteMaximumAgeSeconds")) != 10.
                    || !string(p.get("distance")).equals("SATURATED_EUCLIDEAN_CATEGORY_MAX_NORMALIZED")
                    || !string(p.get("contextRule")).equals("CLAMP_TO_CATEGORY_AXIS_MAXIMA")
                    || !string(p.get("tieBreak")).equals("LEXICAL_GROUP_ID")
                    || !string(p.get("durationRule")).equals("UNCHANGED_WHOLE_MEASURED_TUPLE"))
                    throw new IllegalArgumentException("Frozen saturating dispatch policy changed");
            } else if (!p.keySet().equals(Set.of("mode","maximumAgeMultiplier","absoluteMaximumAgeSeconds","distance","tieBreak","durationRule"))
                    || !string(p.get("mode")).equals("BOUNDED_NEAREST_REGION")
                    || seconds(p.get("maximumAgeMultiplier")) != 2.
                    || seconds(p.get("absoluteMaximumAgeSeconds")) != 10.
                    || !string(p.get("distance")).equals("EUCLIDEAN_CATEGORY_MAX_NORMALIZED")
                    || !string(p.get("tieBreak")).equals("LEXICAL_GROUP_ID")
                    || !string(p.get("durationRule")).equals("UNCHANGED_WHOLE_MEASURED_TUPLE"))
                throw new IllegalArgumentException("Frozen bounded-nearest policy changed");
        }
        try {
            if (!o.get("seed").isJsonPrimitive() || !o.get("seed").getAsJsonPrimitive().isNumber())
                throw new IllegalArgumentException("Numeric seed required");
            seed = o.get("seed").getAsBigDecimal().longValueExact();
        } catch (RuntimeException e) {
            throw new IllegalArgumentException("V6 integer seed required", e);
        }
        episode = string(o.get("episodeId"));
        if (seed < 0 || episode.isBlank() || episode.contains("\0"))
            throw new IllegalArgumentException("Invalid V6 identity");
        JsonObject setup = o.getAsJsonObject("batchSetup");
        if (setup.size() != workers)
            throw new IllegalArgumentException("Every dispatch batch size required");
        for (int n = 1; n <= workers; n++)
            batches.put(n, WorkerControlDelay.parse(setup.get(Integer.toString(n))));
        between = WorkerControlDelay.parse(o.get("betweenSends"));
        JsonArray array = o.getAsJsonArray("groups");
        if (array.isEmpty() || array.size() > 512)
            throw new IllegalArgumentException("Bounded V6 groups required");
        Set<String> ids = new HashSet<>();
        Set<String> categories = new HashSet<>();
        int total = 0;
        for (JsonElement e : array) {
            JsonObject g = e.getAsJsonObject();
            if (!g.keySet().equals(Set.of("id", "firstCollectorSend", "firstWorker", "sendAgeBounds",
                    "workerIdleBounds", "sendAgeBoundsUpperInclusive", "workerIdleBoundsUpperInclusive", "samples")))
                throw new IllegalArgumentException("Invalid V6 group fields");
            String id = string(g.get("id"));
            boolean fc = bool(g.get("firstCollectorSend")), fw = bool(g.get("firstWorker"));
            if (id.isBlank() || id.contains("\0") || !ids.add(id) || fc && !fw || workers == 1 && !fc && fw)
                throw new IllegalArgumentException("Invalid V6 group identity/category");
            Bounds age = bounds(g, "sendAgeBounds", fc), idle = bounds(g, "workerIdleBounds", fw);
            JsonArray samples = g.getAsJsonArray("samples");
            if (samples.isEmpty() || samples.size() > 100000 || (total += samples.size()) > 1000000)
                throw new IllegalArgumentException("Bounded joint samples required");
            double[][] values = new double[samples.size()][3];
            for (int i = 0; i < values.length; i++) {
                JsonArray row = samples.get(i).getAsJsonArray();
                if (row.size() != 3)
                    throw new IllegalArgumentException("Joint tuple must have three entries");
                for (int j = 0; j < 3; j++)
                    values[i][j] = seconds(row.get(j));
                if (values[i][1] + values[i][2] > 86400)
                    throw new IllegalArgumentException("Worker start offset out of bounds");
            }
            groups.add(new Group(id, fc, fw, age, idle, values));
            categories.add(fc + ":" + fw);
        }
        // A first collector send must also be the first use of its worker.
        // Only a multi-worker pool can have a new worker after the first send.
        if (!categories.equals(
                workers == 1 ? Set.of("true:true", "false:false") : Set.of("true:true", "false:true", "false:false")))
            throw new IllegalArgumentException("V6 causal categories incomplete");
        for (int i = 0; i < groups.size(); i++)
            for (int j = i + 1; j < groups.size(); j++) {
                Group a = groups.get(i), b = groups.get(j);
                if (a.firstCollector() == b.firstCollector() && a.firstWorker() == b.firstWorker()
                        && intersects(a.sendAge(), b.sendAge()) && intersects(a.idle(), b.idle()))
                    throw new IllegalArgumentException("Ambiguous joint rectangles");
            }
    }

    static WorkerOverlapDispatchProfile parse(JsonObject value, int workers) {
        return new WorkerOverlapDispatchProfile(value, workers);
    }

    // Batch costs precede send start. The joint tuple is sampled at send start.
    double bookkeeping(int size, int position, String node, int task) {
        if (!batches.containsKey(size) || position < 0 || position >= size)
            throw new IllegalArgumentException("Invalid V6 dispatch batch");
        return position == 0 ? batches.get(size).sample("V4-batch-" + size, node, task)
                : between.sample("V4-between", node, task);
    }

    // Select one rectangle in the matching first-use category and draw an intact
    // row. First use has an absent age on the corresponding axis.
    Draw sample(boolean fc, double sendAge, boolean fw, double idle, String node, int slot, int task) {
        if (fc ? !Double.isNaN(sendAge) : !Double.isFinite(sendAge) || sendAge < 0)
            throw new IllegalArgumentException("Invalid send-age context");
        if (fw ? !Double.isNaN(idle) : !Double.isFinite(idle) || idle < 0)
            throw new IllegalArgumentException("Invalid worker-idle context");
        Group found = null;
        double selectedDistance = 0.;
        boolean extrapolated = false;
        List<Group> category = groups.stream().filter(g -> g.firstCollector() == fc && g.firstWorker() == fw).toList();
        double maxAge = fc ? 1. : category.stream().mapToDouble(g -> g.sendAge().upper()).max().orElse(0.);
        double maxIdle = fw ? 1. : category.stream().mapToDouble(g -> g.idle().upper()).max().orElse(0.);
        if (bounded && (category.isEmpty() || !fc && sendAge > (saturated ? 10. : Math.min(10., 2. * maxAge))
                || !fw && idle > (saturated ? 10. : Math.min(10., 2. * maxIdle))))
            throw new IllegalArgumentException("Context exceeds bounded-nearest age limit");
        for (Group g : groups)
            if (g.firstCollector() == fc && g.firstWorker() == fw
                    && (fc ? Double.isNaN(sendAge) : g.sendAge().contains(sendAge))
                    && (fw ? Double.isNaN(idle) : g.idle().contains(idle))) {
                if (found != null)
                    throw new IllegalArgumentException("Ambiguous V6 activity context");
                found = g;
            }
        // V3 caps ages for nearest-region selection and reports distance using the
        // original ages. Event timestamps and the selected tuple are unchanged.
        if (found == null && bounded) {
            double best = Double.POSITIVE_INFINITY;
            for (Group g : category) {
                double d = (fc ? 0. : Math.pow(gap(saturated ? Math.min(sendAge,maxAge) : sendAge, g.sendAge()) / maxAge, 2))
                        + (fw ? 0. : Math.pow(gap(saturated ? Math.min(idle,maxIdle) : idle, g.idle()) / maxIdle, 2));
                if (d < best || d == best && (found == null || g.id().compareTo(found.id()) < 0)) {
                    found = g;
                    best = d;
                }
            }
            if (found != null) {
                extrapolated = true;
                selectedDistance = saturated
                    ? Math.sqrt((fc ? 0. : Math.pow(gap(sendAge,found.sendAge())/maxAge,2))
                        +(fw ? 0. : Math.pow(gap(idle,found.idle())/maxIdle,2)))
                    : Math.sqrt(best);
            }
        }
        if (found == null)
            throw new IllegalArgumentException(String.format(Locale.ROOT,
                    "Unsupported V6 joint activity context: episode=%s node=%s task=%d slot=%d firstCollectorSend=%s firstWorker=%s sendAgeSeconds=%s workerIdleSeconds=%s",
                    episode, node, task, slot, fc, fw, Double.toString(sendAge), Double.toString(idle)));
        if (node.contains("\0"))
            throw new IllegalArgumentException("Invalid node identity");
        // Sample an intact row with a stable key so event interleaving cannot change the draw.
        String key = "V6\0" + seed + "\0" + episode + "\0" + found.id() + "\0" + node + "\0" + slot + "\0" + task;
        try {
            int i = (int) Math.floorMod(ByteBuffer
                    .wrap(MessageDigest.getInstance("SHA-256").digest(key.getBytes(StandardCharsets.UTF_8))).getLong(),
                    (long) found.samples().length);
            double[] row = found.samples()[i];
            return new Draw(row[0], row[1], row[2], found.id(), i,
                    bounded ? (extrapolated ? (saturated && ((!fc && sendAge>maxAge)||(!fw && idle>maxIdle)) ? "SATURATED_REGION" : "NEAREST_REGION") : "MEASURED") : "STRICT", selectedDistance);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static double gap(double value, Bounds bounds) {
        return Math.max(Math.max(bounds.lower() - value, 0.), value - bounds.upper());
    }

    private static Bounds bounds(JsonObject g, String key, boolean inactive) {
        boolean upper = bool(g.get(key + "UpperInclusive"));
        JsonElement e = g.get(key);
        if (inactive) {
            if (!e.isJsonNull() || upper)
                throw new IllegalArgumentException("Inactive context axis must be null");
            return null;
        }
        if (!e.isJsonArray() || e.getAsJsonArray().size() != 2)
            throw new IllegalArgumentException("Context interval required");
        double a = seconds(e.getAsJsonArray().get(0)), b = seconds(e.getAsJsonArray().get(1));
        if (b <= a)
            throw new IllegalArgumentException("Positive context width required");
        return new Bounds(a, b, upper);
    }

    private static boolean intersects(Bounds a, Bounds b) {
        if (a == null || b == null)
            return a == b;
        double lo = Math.max(a.lower(), b.lower()), hi = Math.min(a.upper(), b.upper());
        return lo < hi || lo == hi && a.contains(lo) && b.contains(lo);
    }

    private static String string(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isString())
            throw new IllegalArgumentException("String required");
        return e.getAsString();
    }

    private static boolean bool(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isBoolean())
            throw new IllegalArgumentException("Boolean required");
        return e.getAsBoolean();
    }

    private static double seconds(JsonElement e) {
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber())
            throw new IllegalArgumentException("Numeric duration required");
        double v = e.getAsDouble();
        if (!Double.isFinite(v) || v < 0 || v > 86400)
            throw new IllegalArgumentException("Finite bounded duration required");
        return v;
    }
}
