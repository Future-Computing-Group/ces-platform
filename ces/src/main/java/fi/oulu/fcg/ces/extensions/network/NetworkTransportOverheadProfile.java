package fi.oulu.fcg.ces.extensions.network;

/**
 * Application-transport overhead that is outside link propagation,
 * serialization, queueing, and server service.
 *
 * <p>The profile is sampled once per task transaction. It represents measured
 * HTTP/TCP/socket overhead and must not be used to hide an unmeasured link
 * delay. Samples and their provenance are supplied by the experiment config.</p>
 */
public final class NetworkTransportOverheadProfile {
    public static final NetworkTransportOverheadProfile NONE =
            new NetworkTransportOverheadProfile(new double[0], 0L);

    private final double[] samplesSeconds;
    private final long seed;

    public NetworkTransportOverheadProfile(double[] samplesSeconds, long seed) {
        if (samplesSeconds == null) {
            throw new IllegalArgumentException("transport-overhead samples are required");
        }
        for (double value : samplesSeconds) {
            if (!Double.isFinite(value) || value < 0.0) {
                throw new IllegalArgumentException(
                        "transport-overhead samples must be finite and non-negative");
            }
        }
        this.samplesSeconds = samplesSeconds.clone();
        this.seed = seed;
    }

    public boolean isEnabled() {
        return samplesSeconds.length > 0;
    }

    public int sampleCount() {
        return samplesSeconds.length;
    }

    public double sampleForTask(int taskId) {
        if (!isEnabled()) {
            return 0.0;
        }
        long mixed = seed ^ Integer.toUnsignedLong(taskId);
        mixed ^= mixed >>> 33;
        mixed *= 0xff51afd7ed558ccdl;
        mixed ^= mixed >>> 33;
        int index = (int) Math.floorMod(mixed, samplesSeconds.length);
        return samplesSeconds[index];
    }
}
