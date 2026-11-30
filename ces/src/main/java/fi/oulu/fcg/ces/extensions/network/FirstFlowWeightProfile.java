package fi.oulu.fcg.ces.extensions.network;

import java.util.SplittableRandom;

/** Immutable empirical service weights; this is not a TCP congestion model. */
public final class FirstFlowWeightProfile {
    public static final FirstFlowWeightProfile NONE = new FirstFlowWeightProfile();
    private final double[] weights;
    private final long seed;

    private FirstFlowWeightProfile() { weights = new double[0]; seed = 0; }

    public FirstFlowWeightProfile(double[] samples, long seed) {
        if (samples == null || samples.length == 0 || samples.length > 100000 || seed < 0)
            throw new IllegalArgumentException("A bounded nonempty empirical bank and nonnegative seed are required");
        weights = samples.clone();
        for (double weight : weights)
            if (!Double.isFinite(weight) || weight < 1 || weight > 16)
                throw new IllegalArgumentException("Empirical first-flow weights must be finite and in [1,16]");
        this.seed = seed;
    }

    public boolean isEnabled() { return weights.length != 0; }

    /** Draw by causal identity, never by future traffic or a shared global RNG. */
    public double draw(int linkId, long busyPeriod) {
        if (!isEnabled() || linkId < 0 || busyPeriod < 0)
            throw new IllegalStateException("Valid profile, link identity and causal period are required");
        long key = mix(seed ^ mix(linkId + 0x9e3779b97f4a7c15L)
                            ^ mix(busyPeriod + 0xd1b54a32d192ed03L));
        return weights[new SplittableRandom(key).nextInt(weights.length)];
    }

    private static long mix(long value) {
        value = (value ^ (value >>> 30)) * 0xbf58476d1ce4e5b9L;
        value = (value ^ (value >>> 27)) * 0x94d049bb133111ebL;
        return value ^ (value >>> 31);
    }
}
