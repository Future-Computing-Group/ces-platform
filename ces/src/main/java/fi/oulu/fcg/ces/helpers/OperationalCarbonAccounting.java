package fi.oulu.fcg.ces.helpers;

/** Unit-safe location-based operational-carbon calculations. */
public final class OperationalCarbonAccounting {

    private OperationalCarbonAccounting() {
    }

    /**
     * Converts metered IT energy to location-based operational emissions.
     *
     * @param itEnergyWh metered IT energy in watt-hours
     * @param facilityPue facility PUE; use 1 for end devices
     * @param intensityGco2PerKWh electricity intensity in gCO2e/kWh
     * @return operational emissions in gCO2e
     */
    public static double emissionsGco2(
            double itEnergyWh,
            double facilityPue,
            double intensityGco2PerKWh) {
        requireNonNegativeFinite("itEnergyWh", itEnergyWh);
        if (!Double.isFinite(facilityPue) || facilityPue < 1.0) {
            throw new IllegalArgumentException("facilityPue must be finite and at least 1");
        }
        requireNonNegativeFinite("intensityGco2PerKWh", intensityGco2PerKWh);
        return itEnergyWh / 1_000.0 * facilityPue * intensityGco2PerKWh;
    }

    public static double rateGco2PerHour(double emissionsGco2, double durationSeconds) {
        requireNonNegativeFinite("emissionsGco2", emissionsGco2);
        if (!Double.isFinite(durationSeconds) || durationSeconds <= 0.0) {
            throw new IllegalArgumentException("durationSeconds must be finite and positive");
        }
        return emissionsGco2 / (durationSeconds / 3_600.0);
    }

    /**
     * Returns the energy-metering horizon used for rate normalization.
     *
     * <p>CES can stop generating tasks at the configured duration and then keep
     * running while admitted work drains. Energy meters continue during that
     * drain, so the matching denominator is the later of the configured horizon
     * and the final simulation clock.</p>
     */
    public static double meteredHorizonSeconds(
            double configuredDurationSeconds,
            double finalSimulationClockSeconds) {
        requirePositiveFinite("configuredDurationSeconds", configuredDurationSeconds);
        requireNonNegativeFinite("finalSimulationClockSeconds", finalSimulationClockSeconds);
        return Math.max(configuredDurationSeconds, finalSimulationClockSeconds);
    }

    private static void requireNonNegativeFinite(String name, double value) {
        if (!Double.isFinite(value) || value < 0.0) {
            throw new IllegalArgumentException(name + " must be finite and non-negative");
        }
    }

    private static void requirePositiveFinite(String name, double value) {
        if (!Double.isFinite(value) || value <= 0.0) {
            throw new IllegalArgumentException(name + " must be finite and positive");
        }
    }
}
