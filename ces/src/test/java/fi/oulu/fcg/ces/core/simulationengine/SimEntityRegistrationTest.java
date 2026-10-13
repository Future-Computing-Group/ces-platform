package fi.oulu.fcg.ces.core.simulationengine;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class SimEntityRegistrationTest {

    @Test
    public void idsPreserveLegacyAssignableClassCounting() {
        PureEdgeSim simulation = new PureEdgeSim();

        BaseEntity base0 = new BaseEntity(simulation);
        DerivedEntity derived0 = new DerivedEntity(simulation);
        BaseEntity base2 = new BaseEntity(simulation);
        DerivedEntity derived1 = new DerivedEntity(simulation);
        OtherEntity other0 = new OtherEntity(simulation);
        OtherEntity other1 = new OtherEntity(simulation);

        assertEquals(0, base0.getId());
        assertEquals(0, derived0.getId());
        assertEquals(2, base2.getId());
        assertEquals(1, derived1.getId());
        assertEquals(0, other0.getId());
        assertEquals(1, other1.getId());
    }

    @Test(expected = IllegalArgumentException.class)
    public void nullEntityRegistrationFailsFast() {
        new PureEdgeSim().registerEntity(null);
    }

    @Test
    public void registrationCountersAreReleasedWithEntitiesAtSimulationEnd() {
        PureEdgeSim simulation = new PureEdgeSim();
        new BaseEntity(simulation);

        simulation.start();

        assertEquals(0, new BaseEntity(simulation).getId());
    }

    private static class BaseEntity extends SimEntity {
        BaseEntity(PureEdgeSim simulation) {
            super(simulation);
        }

        @Override protected void startInternal() { }
        @Override protected void onSimulationEnd() { }
        @Override protected void processEvent(Event event) { }
    }

    private static final class DerivedEntity extends BaseEntity {
        DerivedEntity(PureEdgeSim simulation) {
            super(simulation);
        }
    }

    private static final class OtherEntity extends SimEntity {
        OtherEntity(PureEdgeSim simulation) {
            super(simulation);
        }

        @Override protected void startInternal() { }
        @Override protected void onSimulationEnd() { }
        @Override protected void processEvent(Event event) { }
    }
}
