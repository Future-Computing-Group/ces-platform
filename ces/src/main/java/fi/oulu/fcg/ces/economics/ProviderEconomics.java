package fi.oulu.fcg.ces.economics;

import java.util.Locale;

/**
 * Calibrated economic parameters shared by every priced CES provider.
 *
 * <p>Pricing agents continue to operate on the numerically stable action range
 * {@code [0,1]}. The action is mapped linearly to a currency tariff per giga
 * instruction (GI), so a task of {@code L} MI at action {@code a} is contracted
 * for {@code a * maxTariffPerGi * L / 1000}. Energy prices are expressed per
 * kWh and all provider costs and revenues use {@link #currencyCode()}.</p>
 */
public record ProviderEconomics(
        String currencyCode,
        double electricityPricePerKWh,
        double powerUsageEffectiveness,
        double maxTariffPerGi,
        double referencePriceAction,
        double ingressCostPerGb,
        double egressCostPerGb,
        double slaPenaltyFraction,
        double edgeInfrastructureCostPerServerHour,
        double cloudInfrastructureCostPerServerHour) {

    public static final double MI_PER_GI = 1_000.0;
    public static final double BITS_PER_GB = 8_000_000_000.0;
    public static final double WATT_SECONDS_PER_KWH = 3_600_000.0;

    /**
     * Evidence-anchored benchmark defaults. Electricity is the 2025 U.S.
     * commercial average, PUE is the 2024 Uptime Institute industry average,
     * and egress and SLA values follow a public-cloud Internet-transfer and
     * minimum-credit scenario. Infrastructure rates and the compute tariff are
     * explicit amortization/calibration assumptions, not observed market facts.
     */
    public static ProviderEconomics defaults() {
        return new ProviderEconomics(
                "USD",
                0.1341,
                1.56,
                5.555555555555556e-6,
                0.50,
                0.0,
                0.09,
                0.10,
                0.16,
                0.50);
    }

    public ProviderEconomics {
        if (currencyCode == null || !currencyCode.matches("[A-Z]{3}")) {
            throw new IllegalArgumentException("currencyCode must be a three-letter uppercase code");
        }
        currencyCode = currencyCode.toUpperCase(Locale.ROOT);
        requireNonNegativeFinite("electricityPricePerKWh", electricityPricePerKWh);
        requireFiniteAtLeast("powerUsageEffectiveness", powerUsageEffectiveness, 1.0);
        requirePositiveFinite("maxTariffPerGi", maxTariffPerGi);
        requireUnitInterval("referencePriceAction", referencePriceAction);
        requireNonNegativeFinite("ingressCostPerGb", ingressCostPerGb);
        requireNonNegativeFinite("egressCostPerGb", egressCostPerGb);
        requireUnitInterval("slaPenaltyFraction", slaPenaltyFraction);
        requireNonNegativeFinite("edgeInfrastructureCostPerServerHour", edgeInfrastructureCostPerServerHour);
        requireNonNegativeFinite("cloudInfrastructureCostPerServerHour", cloudInfrastructureCostPerServerHour);
    }

    public double tariffPerGi(double normalizedPriceAction) {
        requireUnitInterval("normalizedPriceAction", normalizedPriceAction);
        return normalizedPriceAction * maxTariffPerGi;
    }

    public double contractedCharge(double normalizedPriceAction, double taskMi) {
        requireNonNegativeFinite("taskMi", taskMi);
        return tariffPerGi(normalizedPriceAction) * taskMi / MI_PER_GI;
    }

    public double facilityEnergyKWh(double itPowerWatts, double durationSeconds) {
        requireNonNegativeFinite("itPowerWatts", itPowerWatts);
        requireNonNegativeFinite("durationSeconds", durationSeconds);
        return itPowerWatts * durationSeconds * powerUsageEffectiveness / WATT_SECONDS_PER_KWH;
    }

    public double energyCost(double facilityEnergyKWh) {
        requireNonNegativeFinite("facilityEnergyKWh", facilityEnergyKWh);
        return facilityEnergyKWh * electricityPricePerKWh;
    }

    public double networkCost(double ingressBits, double egressBits) {
        requireNonNegativeFinite("ingressBits", ingressBits);
        requireNonNegativeFinite("egressBits", egressBits);
        return ingressBits / BITS_PER_GB * ingressCostPerGb
                + egressBits / BITS_PER_GB * egressCostPerGb;
    }

    public double infrastructureCost(boolean cloudProvider, int serverCount, double durationSeconds) {
        if (serverCount <= 0) {
            throw new IllegalArgumentException("serverCount must be positive");
        }
        requireNonNegativeFinite("durationSeconds", durationSeconds);
        double hourlyRate = cloudProvider
                ? cloudInfrastructureCostPerServerHour
                : edgeInfrastructureCostPerServerHour;
        return hourlyRate * serverCount * durationSeconds / 3600.0;
    }

    public double slaPenalty(double contractedCharge) {
        requireNonNegativeFinite("contractedCharge", contractedCharge);
        return slaPenaltyFraction * contractedCharge;
    }

    /** Converts a currency/MI marginal cost into the agents' normalized action units. */
    public double normalizedActionCostPerMi(double currencyCostPerMi) {
        requireNonNegativeFinite("currencyCostPerMi", currencyCostPerMi);
        return currencyCostPerMi / (maxTariffPerGi / MI_PER_GI);
    }

    private static void requireUnitInterval(String name, double value) {
        if (!Double.isFinite(value) || value < 0.0 || value > 1.0) {
            throw new IllegalArgumentException(name + " must be finite and in [0,1]");
        }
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

    private static void requireFiniteAtLeast(String name, double value, double minimum) {
        if (!Double.isFinite(value) || value < minimum) {
            throw new IllegalArgumentException(name + " must be finite and at least " + minimum);
        }
    }
}
