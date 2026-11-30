package fi.oulu.fcg.ces.extensions.network;

/** A bounded transaction-level approximation of TCP initial-window stalls. */
public final class TcpSlowStartModel {
    private TcpSlowStartModel() {
    }

    public static double additionalDelaySeconds(
            double bits,
            double bandwidthBitsPerSecond,
            double oneWayLatencySeconds,
            long initialCongestionWindowBytes) {
        if (bits <= 0.0 || initialCongestionWindowBytes <= 0) {
            return 0.0;
        }
        if (!Double.isFinite(bits) || !Double.isFinite(bandwidthBitsPerSecond)
                || bandwidthBitsPerSecond <= 0.0 || !Double.isFinite(oneWayLatencySeconds)
                || oneWayLatencySeconds < 0.0) {
            throw new IllegalArgumentException("TCP slow-start inputs are invalid");
        }
        double remainingBits = bits;
        double windowBits = Math.multiplyExact(initialCongestionWindowBytes, 8L);
        double roundTripSeconds = 2.0 * oneWayLatencySeconds;
        double additional = 0.0;
        while (remainingBits > windowBits) {
            double flightBits = Math.min(windowBits, remainingBits);
            additional += Math.max(0.0, roundTripSeconds
                    - flightBits / bandwidthBitsPerSecond);
            remainingBits -= flightBits;
            windowBits *= 2.0;
            if (!Double.isFinite(windowBits)) {
                break;
            }
        }
        return additional;
    }
}
