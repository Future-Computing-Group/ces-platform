package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.List;

import org.junit.Test;

public class OrchestrationDecisionModelTest {

    private static final OrchestrationDecisionModel.Constraints UNBOUNDED =
            new OrchestrationDecisionModel.Constraints(
                    false, 1.0, 1.0, Double.POSITIVE_INFINITY,
                    Double.POSITIVE_INFINITY, Double.POSITIVE_INFINITY);

    @Test
    public void eachPolicyUsesItsDeclaredMetric() {
        var latency = candidate(0, 0.1, 4.0, 4.0, 4.0, 4.0);
        var energy = candidate(1, 2.0, 0.1, 3.0, 3.0, 3.0);
        var payment = candidate(2, 3.0, 3.0, 0.1, 2.0, 2.0);
        var carbon = candidate(3, 4.0, 2.0, 2.0, 0.1, 1.0);
        List<OrchestrationDecisionModel.Candidate> candidates =
                List.of(latency, energy, payment, carbon);

        assertEquals(0, select(candidates, OrchestrationDecisionModel.Policy.LATENCY_FIRST));
        assertEquals(1, select(candidates, OrchestrationDecisionModel.Policy.ENERGY_FIRST));
        assertEquals(2, select(candidates, OrchestrationDecisionModel.Policy.PAYMENT_FIRST));
        assertEquals(3, select(candidates, OrchestrationDecisionModel.Policy.CARBON_FIRST));
        assertEquals(3, select(candidates, OrchestrationDecisionModel.Policy.WEIGHTED));
    }

    @Test
    public void hardConstraintsAreAppliedBeforeEveryObjective() {
        var fastButUnsafe = new OrchestrationDecisionModel.Candidate(
                0, 0.8, 11.0, 0.1, 0.1, 0.1, 0.1);
        var feasible = new OrchestrationDecisionModel.Candidate(
                1, 0.7, 5.0, 1.0, 1.0, 1.0, 1.0);
        var constraints = new OrchestrationDecisionModel.Constraints(
                true, 1.0, 1.25, 10.0, 2.0, 2.0);

        for (var policy : OrchestrationDecisionModel.Policy.values()) {
            var selected = OrchestrationDecisionModel.select(
                    List.of(fastButUnsafe, feasible), policy, constraints);
            assertTrue(selected.isPresent());
            assertEquals(1, selected.orElseThrow().nodeIndex());
        }
    }

    @Test
    public void returnsEmptyWhenNoCandidateMeetsTheDeadline() {
        var candidate = candidate(0, 1.01, 0.1, 0.1, 0.1, 0.1);
        var constraints = new OrchestrationDecisionModel.Constraints(
                true, 1.0, 1.0, 1.0, 1.0, 1.0);

        assertTrue(OrchestrationDecisionModel.select(
                List.of(candidate), OrchestrationDecisionModel.Policy.LATENCY_FIRST,
                constraints).isEmpty());
    }

    @Test
    public void exactTiesPreserveCandidateOrder() {
        var first = candidate(7, 1.0, 1.0, 1.0, 1.0, 1.0);
        var second = candidate(3, 1.0, 1.0, 1.0, 1.0, 1.0);
        assertEquals(7, select(List.of(first, second),
                OrchestrationDecisionModel.Policy.CARBON_FIRST));
    }

    @Test
    public void primitiveFeasibilityMatchesCandidateFeasibility() {
        var candidate = new OrchestrationDecisionModel.Candidate(
                4, 0.7, 5.0, 1.5, 0.8, 0.4, 0.2);
        var constraints = new OrchestrationDecisionModel.Constraints(
                true, 1.0, 1.25, 10.0, 2.0, 1.0);

        assertEquals(
                OrchestrationDecisionModel.isFeasible(candidate, constraints),
                OrchestrationDecisionModel.isFeasible(
                        candidate.completionSeconds(), candidate.deviceEnergyJoules(),
                        candidate.payment(), candidate.carbonGco2(),
                        constraints.enforceDeadline(), constraints.deadlineSeconds(),
                        constraints.completionSafetyMargin(),
                        constraints.deviceEnergyBudgetJoules(), constraints.maxPayment(),
                        constraints.maxCarbonGco2()));
    }

    @Test
    public void primitiveObjectivesMatchCandidateSelectionMetrics() {
        var candidate = candidate(5, 0.7, 0.6, 0.5, 0.4, 0.3);
        assertEquals(0.7, primitiveObjective(candidate,
                OrchestrationDecisionModel.Policy.LATENCY_FIRST), 0.0);
        assertEquals(0.6, primitiveObjective(candidate,
                OrchestrationDecisionModel.Policy.ENERGY_FIRST), 0.0);
        assertEquals(0.5, primitiveObjective(candidate,
                OrchestrationDecisionModel.Policy.PAYMENT_FIRST), 0.0);
        assertEquals(0.4, primitiveObjective(candidate,
                OrchestrationDecisionModel.Policy.CARBON_FIRST), 0.0);
        assertEquals(0.3, primitiveObjective(candidate,
                OrchestrationDecisionModel.Policy.WEIGHTED), 0.0);
    }

    @Test
    public void seededMarketTieBreakIsOrderIndependent() {
        var a = marketCandidate(0, "provider-a", "a-1");
        var b = marketCandidate(1, "provider-b", "b-1");

        var forward = OrchestrationDecisionModel.select(
                List.of(a, b), OrchestrationDecisionModel.Policy.PAYMENT_FIRST,
                UNBOUNDED, 1234L).orElseThrow();
        var reversed = OrchestrationDecisionModel.select(
                List.of(b, a), OrchestrationDecisionModel.Policy.PAYMENT_FIRST,
                UNBOUNDED, 1234L).orElseThrow();

        assertEquals(forward.providerId(), reversed.providerId());
        assertEquals(forward.candidateId(), reversed.candidateId());
    }

    @Test
    public void seededMarketTieBreakDoesNotPrivilegeOneProvider() {
        var a = marketCandidate(0, "provider-a", "a-1");
        var b = marketCandidate(1, "provider-b", "b-1");
        int selectedA = 0;
        int repetitions = 10_000;
        for (long seed = 0; seed < repetitions; seed++) {
            var selected = OrchestrationDecisionModel.select(
                    List.of(a, b), OrchestrationDecisionModel.Policy.PAYMENT_FIRST,
                    UNBOUNDED, seed).orElseThrow();
            if ("provider-a".equals(selected.providerId())) {
                selectedA++;
            }
        }
        assertTrue(Math.abs(selectedA - repetitions / 2) < repetitions * 0.02);
    }

    private static int select(List<OrchestrationDecisionModel.Candidate> candidates,
            OrchestrationDecisionModel.Policy policy) {
        return OrchestrationDecisionModel.select(candidates, policy, UNBOUNDED)
                .orElseThrow().nodeIndex();
    }

    private static OrchestrationDecisionModel.Candidate candidate(
            int index, double latency, double energy, double payment,
            double carbon, double weighted) {
        return new OrchestrationDecisionModel.Candidate(
                index, latency, energy * 3_600_000.0, energy, payment, carbon, weighted);
    }

    private static OrchestrationDecisionModel.Candidate marketCandidate(
            int index, String providerId, String candidateId) {
        return new OrchestrationDecisionModel.Candidate(
                index, providerId, candidateId, 1.0, 1.0,
                1.0, 1.0, 1.0, 1.0);
    }

    private static double primitiveObjective(
            OrchestrationDecisionModel.Candidate candidate,
            OrchestrationDecisionModel.Policy policy) {
        return OrchestrationDecisionModel.objective(
                policy, candidate.completionSeconds(), candidate.totalEnergyKWh(),
                candidate.payment(), candidate.carbonGco2(), candidate.weightedCost());
    }
}
