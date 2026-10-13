package fi.oulu.fcg.ces.providers;

import fi.oulu.fcg.ces.economics.ProviderEconomics;

/**
 * Immutable administrative provider definition used by the market broker,
 * pricing controllers, contracts, and accounting ledgers.
 */
public record ProviderConfiguration(
        String id,
        String name,
        ControlTopology controlTopology,
        PricingModel pricingModel,
        float fixedPrice,
        float lowThreshold,
        float highThreshold,
        float minimumPrice,
        float maximumPrice,
        ProviderEconomics economics) {

    public enum ControlTopology {
        CENTRALIZED,
        DECENTRALIZED
    }

    public enum PricingModel {
        FIXED,
        LOAD_PROPORTIONAL
    }

    public ProviderConfiguration {
        if (id == null || id.isBlank() || !id.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,63}")) {
            throw new IllegalArgumentException("Provider id must be a portable non-empty identifier");
        }
        if (name == null || name.isBlank() || name.contains(",")) {
            throw new IllegalArgumentException("Provider name must not be blank or contain commas");
        }
        if (controlTopology == null || pricingModel == null || economics == null) {
            throw new IllegalArgumentException("Provider topology, pricing model, and economics are required");
        }
        if (!Float.isFinite(fixedPrice) || fixedPrice < 0.0f || fixedPrice > 1.0f) {
            throw new IllegalArgumentException("Provider fixed price must be in [0,1]");
        }
        if (!Float.isFinite(lowThreshold) || !Float.isFinite(highThreshold)
                || lowThreshold < 0.0f || highThreshold > 1.0f || lowThreshold >= highThreshold) {
            throw new IllegalArgumentException(
                    "Provider load-proportional thresholds must satisfy 0 <= low < high <= 1");
        }
        if (!Float.isFinite(minimumPrice) || !Float.isFinite(maximumPrice)
                || minimumPrice < 0.0f || maximumPrice > 1.0f
                || minimumPrice > maximumPrice) {
            throw new IllegalArgumentException(
                    "Provider posted-price range must satisfy 0 <= minimum <= maximum <= 1");
        }
    }
}
