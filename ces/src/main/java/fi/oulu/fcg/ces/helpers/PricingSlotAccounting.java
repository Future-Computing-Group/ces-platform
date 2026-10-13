package fi.oulu.fcg.ces.helpers;

/**
 * Immutable provider ledger for one cash-flow accounting interval.
 *
 * <p>Revenue is recognized only for successful result delivery. Compute energy,
 * network cost, and SLA penalties are outcome-aware and include unsuccessful
 * work. Idle facility energy and infrastructure amortization are elapsed-time
 * costs. Every monetary field uses the configured provider currency.</p>
 */
public record PricingSlotAccounting(
        int admittedTasks,
        double admittedMi,
        int successfulTasks,
        int failedTasks,
        int rightCensoredTasks,
        double successfulMi,
        double executedMi,
        double realizedRevenue,
        double computeEnergyKWh,
        double idleEnergyKWh,
        double computeEnergyCost,
        double idleEnergyCost,
        double networkCost,
        double infrastructureCost,
        double slaPenaltyCost) {

    public PricingSlotAccounting {
        if (admittedTasks < 0 || successfulTasks < 0 || failedTasks < 0 || rightCensoredTasks < 0) {
            throw new IllegalArgumentException("Task counts cannot be negative");
        }
        requireNonNegativeFinite("admittedMi", admittedMi);
        requireNonNegativeFinite("successfulMi", successfulMi);
        requireNonNegativeFinite("executedMi", executedMi);
        requireNonNegativeFinite("realizedRevenue", realizedRevenue);
        requireNonNegativeFinite("computeEnergyKWh", computeEnergyKWh);
        requireNonNegativeFinite("idleEnergyKWh", idleEnergyKWh);
        requireNonNegativeFinite("computeEnergyCost", computeEnergyCost);
        requireNonNegativeFinite("idleEnergyCost", idleEnergyCost);
        requireNonNegativeFinite("networkCost", networkCost);
        requireNonNegativeFinite("infrastructureCost", infrastructureCost);
        requireNonNegativeFinite("slaPenaltyCost", slaPenaltyCost);
        double miTolerance = 1e-9 * Math.max(1.0, successfulMi);
        if (successfulMi > executedMi + miTolerance) {
            throw new IllegalArgumentException("Successful MI cannot exceed executed MI");
        }
    }

    public int resolvedTasks() {
        return successfulTasks + failedTasks + rightCensoredTasks;
    }

    public double variableOperatingCost() {
        return computeEnergyCost + networkCost + slaPenaltyCost;
    }

    public double fixedOperatingCost() {
        return idleEnergyCost + infrastructureCost;
    }

    public double totalCost() {
        return variableOperatingCost() + fixedOperatingCost();
    }

    public double marginalProfit() {
        return realizedRevenue - variableOperatingCost();
    }

    public double netProfit() {
        return realizedRevenue - totalCost();
    }

    /** Revenue-weighted tariff per GI for successfully returned work. */
    public double averageContractedTariffPerGi() {
        return successfulMi > 0.0 ? realizedRevenue / (successfulMi / 1_000.0) : 0.0;
    }

    private static void requireNonNegativeFinite(String name, double value) {
        if (!Double.isFinite(value) || value < 0.0) {
            throw new IllegalArgumentException(name + " must be finite and non-negative");
        }
    }
}
