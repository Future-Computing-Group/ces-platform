package fi.oulu.fcg.ces.benchmark;

import fi.oulu.fcg.ces.core.simulationengine.FutureQueue;
import fi.oulu.fcg.ces.core.simulationmanager.SimulationManager;
import fi.oulu.fcg.ces.core.taskgenerator.Task;
import fi.oulu.fcg.ces.defaultclasses.CesTaskGenerator;
import fi.oulu.fcg.ces.defaultclasses.CesTask;

/**
 * Minimal RQ3c adapter that retains CES's native Poisson generator while
 * replacing its internal seed with the prospectively frozen campaign seed.
 */
public final class Rq3cPoissonTaskGenerator extends CesTaskGenerator {
    private final long campaignSeed;

    public Rq3cPoissonTaskGenerator(SimulationManager simulationManager) {
        super(simulationManager);
        campaignSeed = requiredSeed();
        random.setSeed(campaignSeed);
        if (Boolean.getBoolean("rq3.edgecloudsim.matched")) {
            setCustomTaskClass(PositiveWorkTask.class);
        }
    }

    /** The paired EdgeCloudSim study uses CloudSim's native minimum of one MI. */
    public static final class PositiveWorkTask extends CesTask {
        public PositiveWorkTask(int id) {
            super(id);
        }

        @Override
        public void setLength(double length) {
            if (!Double.isFinite(length) || length < 0) {
                throw new IllegalArgumentException("Invalid CPU work: " + length);
            }
            super.setLength(Math.max(1, length));
        }
    }

    @Override
    public FutureQueue<Task> generate() {
        long started = System.nanoTime();
        FutureQueue<Task> tasks = super.generate();
        long elapsed = System.nanoTime() - started;
        long[] applications = new long[3];
        long[] seconds = new long[60];
        for (java.util.Iterator<Task> iterator = tasks.iterator(); iterator.hasNext();) {
            Task task = iterator.next();
            int application = task.getApplicationID();
            int second = (int) Math.floor(task.getTime());
            if (application >= 0 && application < applications.length) {
                applications[application]++;
            }
            if (second >= 0 && second < seconds.length) {
                seconds[second]++;
            }
        }
        double expectedPerSecond = tasks.size() / 60.0;
        double chiSquare = 0.0;
        for (long count : seconds) {
            double difference = count - expectedPerSecond;
            chiSquare += difference * difference / expectedPerSecond;
        }
        System.out.printf(
                "RQ3C_WORKLOAD seed=%d tasks=%d app0=%d app1=%d app2=%d second_chi_square=%.9f generation_seconds=%.9f generator=seeded_poisson%n",
                campaignSeed, tasks.size(), applications[0], applications[1], applications[2], chiSquare,
                elapsed / 1_000_000_000.0);
        return tasks;
    }

    static long requiredSeed() {
        String value = System.getProperty("rq3c.seed");
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException("Missing -Drq3c.seed for the frozen RQ3c generator");
        }
        return Long.parseLong(value);
    }
}
