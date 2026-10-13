package fi.oulu.fcg.ces.defaultclasses;

import java.util.List;
import java.util.Optional;
import java.util.ArrayList;
import java.util.Comparator;

/**
 * Pure, deterministic feasibility and objective ordering for task placement.
 *
 * <p>All hard constraints are evaluated before an objective is applied. This
 * keeps latency-, carbon-, energy-, and payment-first experiments comparable:
 * changing the objective cannot silently relax a deadline, battery, payment,
 * or per-task carbon constraint.</p>
 */
final class OrchestrationDecisionModel {

    enum Policy {
        WEIGHTED,
        LATENCY_FIRST,
        CARBON_FIRST,
        ENERGY_FIRST,
        PAYMENT_FIRST;

        static Policy parse(String value) {
            try {
                return Policy.valueOf(value);
            } catch (RuntimeException exception) {
                throw new IllegalArgumentException("Unsupported decision policy: " + value, exception);
            }
        }
    }

    record Candidate(
            int nodeIndex,
            String providerId,
            String candidateId,
            double completionSeconds,
            double deviceEnergyJoules,
            double totalEnergyKWh,
            double payment,
            double carbonGco2,
            double weightedCost) {

        Candidate {
            if (providerId == null || providerId.isBlank()
                    || candidateId == null || candidateId.isBlank()) {
                throw new IllegalArgumentException("Candidate provider and id are required");
            }
            requireNonNegativeFinite("completionSeconds", completionSeconds);
            requireNonNegativeFinite("deviceEnergyJoules", deviceEnergyJoules);
            requireNonNegativeFinite("totalEnergyKWh", totalEnergyKWh);
            requireNonNegativeFinite("payment", payment);
            requireNonNegativeFinite("carbonGco2", carbonGco2);
            requireNonNegativeFinite("weightedCost", weightedCost);
        }

        Candidate(int nodeIndex, double completionSeconds, double deviceEnergyJoules,
                double totalEnergyKWh, double payment, double carbonGco2,
                double weightedCost) {
            this(nodeIndex, "LEGACY", Integer.toString(nodeIndex), completionSeconds,
                    deviceEnergyJoules, totalEnergyKWh, payment, carbonGco2, weightedCost);
        }
    }

    record Constraints(
            boolean enforceDeadline,
            double deadlineSeconds,
            double completionSafetyMargin,
            double deviceEnergyBudgetJoules,
            double maxPayment,
            double maxCarbonGco2) {

        Constraints {
            requireNonNegativeFinite("deadlineSeconds", deadlineSeconds);
            if (!Double.isFinite(completionSafetyMargin) || completionSafetyMargin < 1.0) {
                throw new IllegalArgumentException("completionSafetyMargin must be finite and at least 1");
            }
            requireNonNegativeOrInfinity("deviceEnergyBudgetJoules", deviceEnergyBudgetJoules);
            requireNonNegativeOrInfinity("maxPayment", maxPayment);
            requireNonNegativeOrInfinity("maxCarbonGco2", maxCarbonGco2);
        }
    }

    private OrchestrationDecisionModel() {
    }

    static Optional<Candidate> select(
            List<Candidate> candidates,
            Policy policy,
            Constraints constraints) {
        Candidate selected = null;
        double selectedObjective = Double.POSITIVE_INFINITY;
        for (Candidate candidate : candidates) {
            if (!isFeasible(candidate, constraints)) {
                continue;
            }
            double objective = objective(candidate, policy);
            // Strict comparison deliberately preserves input order for exact ties.
            if (selected == null || objective < selectedObjective) {
                selected = candidate;
                selectedObjective = objective;
            }
        }
        return Optional.ofNullable(selected);
    }

    /**
     * Selects with a seeded, order-independent tie break for market experiments.
     * Candidates are ordered by immutable provider/candidate ids before indexing,
     * so Java collection order cannot privilege the first configured provider.
     */
    static Optional<Candidate> select(
            List<Candidate> candidates,
            Policy policy,
            Constraints constraints,
            long tieSeed) {
        List<Candidate> feasible = new ArrayList<>();
        double minimum = Double.POSITIVE_INFINITY;
        for (Candidate candidate : candidates) {
            if (!isFeasible(candidate, constraints)) {
                continue;
            }
            double value = objective(candidate, policy);
            if (value < minimum) {
                minimum = value;
            }
            feasible.add(candidate);
        }
        if (feasible.isEmpty()) {
            return Optional.empty();
        }
        final double best = minimum;
        double tolerance = 1e-12 * Math.max(1.0, Math.abs(best));
        List<Candidate> tied = feasible.stream()
                .filter(candidate -> Math.abs(objective(candidate, policy) - best) <= tolerance)
                .sorted(Comparator.comparing(Candidate::providerId)
                        .thenComparing(Candidate::candidateId))
                .toList();
        long mixed = mix64(tieSeed);
        int index = (int) Long.remainderUnsigned(mixed, tied.size());
        return Optional.of(tied.get(index));
    }

    private static long mix64(long value) {
        long mixed = value;
        mixed ^= mixed >>> 30;
        mixed *= 0xbf58476d1ce4e5b9L;
        mixed ^= mixed >>> 27;
        mixed *= 0x94d049bb133111ebL;
        return mixed ^ (mixed >>> 31);
    }

    static boolean isFeasible(Candidate candidate, Constraints constraints) {
        return isFeasible(candidate.completionSeconds(), candidate.deviceEnergyJoules(),
                candidate.payment(), candidate.carbonGco2(), constraints.enforceDeadline(),
                constraints.deadlineSeconds(), constraints.completionSafetyMargin(),
                constraints.deviceEnergyBudgetJoules(), constraints.maxPayment(),
                constraints.maxCarbonGco2());
    }

    static boolean isFeasible(double completionSeconds, double deviceEnergyJoules,
            double payment, double carbonGco2, boolean enforceDeadline,
            double deadlineSeconds, double completionSafetyMargin,
            double deviceEnergyBudgetJoules, double maxPayment,
            double maxCarbonGco2) {
        return (!enforceDeadline
                    || completionSeconds * completionSafetyMargin <= deadlineSeconds)
                && deviceEnergyJoules <= deviceEnergyBudgetJoules
                && payment <= maxPayment
                && carbonGco2 <= maxCarbonGco2;
    }

    private static double objective(Candidate candidate, Policy policy) {
        return objective(policy, candidate.completionSeconds(), candidate.totalEnergyKWh(),
                candidate.payment(), candidate.carbonGco2(), candidate.weightedCost());
    }

    static double objective(Policy policy, double completionSeconds,
            double totalEnergyKWh, double payment, double carbonGco2,
            double weightedCost) {
        return switch (policy) {
            case WEIGHTED -> weightedCost;
            case LATENCY_FIRST -> completionSeconds;
            case CARBON_FIRST -> carbonGco2;
            case ENERGY_FIRST -> totalEnergyKWh;
            case PAYMENT_FIRST -> payment;
        };
    }

    private static void requireNonNegativeFinite(String name, double value) {
        if (!Double.isFinite(value) || value < 0.0) {
            throw new IllegalArgumentException(name + " must be finite and non-negative");
        }
    }

    private static void requireNonNegativeOrInfinity(String name, double value) {
        if (Double.isNaN(value) || value < 0.0) {
            throw new IllegalArgumentException(name + " must be non-negative or positive infinity");
        }
    }
}
