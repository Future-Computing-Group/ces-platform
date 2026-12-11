package fi.oulu.fcg.ces.extensions.network;

import java.util.Arrays;

/**
 * Immutable, paired empirical latency/throughput trace for one logical path.
 *
 * <p>The backend resolves the starting offset from the experiment seed and
 * stores it in the canonical JSON. The Java engine therefore performs no
 * hidden random draw and replays the same samples on every execution target.</p>
 */
public final class NetworkTraceProfile {
    public enum ReplayMode { HOLD_LAST, LOOP }

    public static final NetworkTraceProfile NONE = new NetworkTraceProfile();

    private final boolean enabled;
    private final double updateIntervalSeconds;
    private final ReplayMode replayMode;
    private final int realizedOffset;
    private final double[] latencySamplesSeconds;
    private final double[] bandwidthSamplesBitsPerSecond;

    private NetworkTraceProfile() {
        this.enabled = false;
        this.updateIntervalSeconds = 1.0;
        this.replayMode = ReplayMode.HOLD_LAST;
        this.realizedOffset = 0;
        this.latencySamplesSeconds = new double[0];
        this.bandwidthSamplesBitsPerSecond = new double[0];
    }

    public NetworkTraceProfile(double updateIntervalSeconds, ReplayMode replayMode,
            int realizedOffset, double[] latencySamplesSeconds,
            double[] bandwidthSamplesBitsPerSecond) {
        if (!Double.isFinite(updateIntervalSeconds) || updateIntervalSeconds <= 0.0) {
            throw new IllegalArgumentException("network trace update interval must be finite and positive");
        }
        if (replayMode == null) {
            throw new IllegalArgumentException("network trace replay mode is required");
        }
        if (latencySamplesSeconds == null || bandwidthSamplesBitsPerSecond == null
                || latencySamplesSeconds.length < 2
                || latencySamplesSeconds.length != bandwidthSamplesBitsPerSecond.length) {
            throw new IllegalArgumentException("network trace requires at least two paired samples");
        }
        if (realizedOffset < 0 || realizedOffset >= latencySamplesSeconds.length) {
            throw new IllegalArgumentException("network trace offset must index an available sample");
        }
        for (double value : latencySamplesSeconds) {
            if (!Double.isFinite(value) || value < 0.0) {
                throw new IllegalArgumentException("network trace latency must be finite and non-negative");
            }
        }
        for (double value : bandwidthSamplesBitsPerSecond) {
            if (!Double.isFinite(value) || value <= 0.0) {
                throw new IllegalArgumentException("network trace bandwidth must be finite and positive");
            }
        }
        this.enabled = true;
        this.updateIntervalSeconds = updateIntervalSeconds;
        this.replayMode = replayMode;
        this.realizedOffset = realizedOffset;
        this.latencySamplesSeconds = latencySamplesSeconds.clone();
        this.bandwidthSamplesBitsPerSecond = bandwidthSamplesBitsPerSecond.clone();
    }

    public boolean isEnabled() {
        return enabled;
    }

    public int sampleCount() {
        return latencySamplesSeconds.length;
    }

    public int indexAt(double simulationSeconds) {
        if (!enabled) {
            return 0;
        }
        long elapsedSlots = Math.max(0L, (long) Math.floor(simulationSeconds / updateIntervalSeconds));
        long rawIndex = (long) realizedOffset + elapsedSlots;
        if (replayMode == ReplayMode.LOOP) {
            return (int) Math.floorMod(rawIndex, latencySamplesSeconds.length);
        }
        return (int) Math.min(rawIndex, latencySamplesSeconds.length - 1L);
    }

    public double latencyAt(double simulationSeconds) {
        return latencySamplesSeconds[indexAt(simulationSeconds)];
    }

    public double bandwidthAt(double simulationSeconds) {
        return bandwidthSamplesBitsPerSecond[indexAt(simulationSeconds)];
    }

    /** Bits a link following this trace carries over [start, end], split at sample boundaries. */
    public double bitsBetween(double start, double end) {
        if (!Double.isFinite(start) || !Double.isFinite(end)) {
            throw new IllegalArgumentException("Trace interval bounds must be finite");
        }
        if (end <= start) {
            return 0.0;
        }
        double bits = 0.0;
        for (double t = start; t < end; ) {
            double next = Math.min(end, sampleEnd(t));
            bits += bandwidthAt(t) * (next - t);
            t = next;
        }
        return bits;
    }

    /** Seconds from start until a link following this trace has carried the given bits. */
    public double secondsToServe(double start, double bits) {
        if (!Double.isFinite(start) || !Double.isFinite(bits) || bits < 0.0) {
            throw new IllegalArgumentException("Trace service inputs must be finite with bits >= 0");
        }
        if (bits == 0.0) {
            return 0.0;
        }
        double t = start;
        double remaining = bits;
        while (true) {
            double rate = bandwidthAt(t);
            double next = sampleEnd(t);
            if (remaining <= rate * (next - t)) {
                return t + remaining / rate - start;
            }
            remaining -= rate * (next - t);
            t = next;
        }
    }

    // End of the sample in force at t; HOLD_LAST holds its last sample forever.
    private double sampleEnd(double t) {
        long slot = Math.max(0L, (long) Math.floor(t / updateIntervalSeconds));
        if (replayMode == ReplayMode.HOLD_LAST
                && (long) realizedOffset + slot >= latencySamplesSeconds.length - 1L) {
            return Double.POSITIVE_INFINITY;
        }
        double end = (slot + 1) * updateIntervalSeconds;
        return end > t ? end : end + updateIntervalSeconds;
    }

    @Override
    public String toString() {
        return "NetworkTraceProfile{" + "samples=" + sampleCount()
                + ", offset=" + realizedOffset + ", replay=" + replayMode
                + ", latencies=" + Arrays.toString(latencySamplesSeconds) + '}';
    }
}
