package fi.oulu.fcg.ces.helpers;

/** Integer allocation of a total by percentage shares. */
public final class Shares {

    private Shares() {
    }

    /**
     * Allocates {@code total} items by percentages that sum to 100 with the
     * largest-remainder method: every share gets the floor of its exact quota, and
     * the items left over go one each to the largest fractional parts (ties to the
     * earlier share).
     *
     * @param percentages shares in percent, finite and non-negative, summing to 100
     * @param total number of items to allocate
     * @return item counts per share, summing to {@code total}
     */
    public static int[] largestRemainder(double[] percentages, int total) {
        int[] counts = new int[percentages.length];
        double[] fractions = new double[percentages.length];
        int allocated = 0;
        for (int i = 0; i < percentages.length; i++) {
            double quota = total * percentages[i] / 100.0;
            counts[i] = (int) Math.floor(quota);
            fractions[i] = quota - counts[i];
            allocated += counts[i];
        }
        for (int left = total - allocated; left > 0; left--) {
            int best = -1;
            for (int i = 0; i < fractions.length; i++) {
                if (fractions[i] >= 0.0 && (best < 0 || fractions[i] > fractions[best])) {
                    best = i;
                }
            }
            counts[best]++;
            fractions[best] = -1.0;
        }
        return counts;
    }

    /** Rejects percentages that are not finite, are negative, or do not sum to 100. */
    public static void requireHundred(double[] percentages, String context) {
        double sum = 0.0;
        for (double percentage : percentages) {
            if (!Double.isFinite(percentage) || percentage < 0.0) {
                throw new IllegalArgumentException(context + " percentages must be finite and non-negative");
            }
            sum += percentage;
        }
        if (percentages.length == 0 || Math.abs(sum - 100.0) > 1e-6) {
            throw new IllegalArgumentException(context + " percentages must sum to 100, got " + sum);
        }
    }
}
