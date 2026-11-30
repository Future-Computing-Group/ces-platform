package fi.oulu.fcg.ces.core.network;

import static org.junit.Assert.*;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.lang.reflect.InvocationTargetException;
import java.util.HashMap;
import java.util.Map;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import fi.oulu.fcg.ces.CesSimulationParameters;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationengine.SimEntity;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;

/** Analytical service-law checks; these do not assert a physical TCP mechanism. */
public class FirstFlowWeightedLinkTest {
    private String oldMode;
    private double oldWeight, oldStep;
    private boolean oldRealistic;
    @Before public void setup() {
        oldMode=CesSimulationParameters.networkServiceDiscipline;
        oldWeight=CesSimulationParameters.networkFirstFlowWeight;
        oldStep=SimulationParameters.networkUpdateInterval;
        oldRealistic=SimulationParameters.realisticNetworkModel;
        CesSimulationParameters.networkServiceDiscipline="WEIGHTED_FLUID";
        CesSimulationParameters.networkFirstFlowWeight=2.0;
        SimulationParameters.networkUpdateInterval=.0001;
        SimulationParameters.realisticNetworkModel=true;
    }
    @After public void restore() {
        CesSimulationParameters.networkServiceDiscipline=oldMode;
        CesSimulationParameters.networkFirstFlowWeight=oldWeight;
        SimulationParameters.networkUpdateInterval=oldStep;
        SimulationParameters.realisticNetworkModel=oldRealistic;
    }
    @Test public void firstCompletesEarlyAndOthersClusterAtConservedCapacity() {
        for (double weight:new double[]{1,1.25,1.5,1.75,2,2.5,3,4}) {
            CesSimulationParameters.networkFirstFlowWeight=weight;
            PureEdgeSim sim=new PureEdgeSim(); Link link=new Link(sim);
            DefaultTask[] tasks=new DefaultTask[4];
            for (int i=0;i<4;i++) { tasks[i]=new DefaultTask(i+1);link.admit(tasks[i]); }
            sim.start();
            assertEquals((weight+3)/weight,link.clock(1),.0005);
            for (int i=2;i<=4;i++) assertEquals(4,link.clock(i),.0005);
            for (DefaultTask task:tasks) assertEquals(link.clock(task.getId()),task.getActualNetworkTime(),1e-9);
        }
    }
    @Test public void allocationConservesInstantaneousRateAndProgress() {
        Link link=new Link(new PureEdgeSim());
        TransferProgress first=link.admit(new DefaultTask(1)),second=link.admit(new DefaultTask(2));
        link.step(.1);
        assertEquals(100,first.getCurrentBandwidth()+second.getCurrentBandwidth(),1e-12);
        assertEquals(10,200-first.getRemainingFileSize()-second.getRemainingFileSize(),1e-10);
        assertEquals(2,first.getCurrentBandwidth()/second.getCurrentBandwidth(),1e-12);
    }
    @Test public void noSuccessorBoostWhileBusyAndNoServiceBeforeArrival() {
        PureEdgeSim sim=new PureEdgeSim();Link link=new Link(sim);
        link.admit(new DefaultTask(1));link.admit(new DefaultTask(2));new Admission(sim,link,3,1.6);
        sim.start();
        assertEquals(1.5,link.clock(1),.0005);
        assertEquals(2.4,link.clock(2),.0005);
        assertEquals(3,link.clock(3),.0005);
    }
    @Test public void idlePeriodResetsFirstFlowIdentity() {
        PureEdgeSim sim=new PureEdgeSim();Link link=new Link(sim);
        link.admit(new DefaultTask(1));link.admit(new DefaultTask(2));
        new Admission(sim,link,3,5);new Admission(sim,link,4,5.0001);sim.start();
        assertEquals(6.49995,link.clock(3),.0005);
        assertEquals(7,link.clock(4),.0005);
    }
    @Test public void configurationRequiresExplicitFiniteNumericWeight() throws Exception {
        parse("{\"mode\":\"WEIGHTED_FLUID\",\"firstFlowWeight\":2.5}");
        assertEquals(2.5,CesSimulationParameters.networkFirstFlowWeight,0);
        for (String bad:new String[]{"{\"mode\":\"WEIGHTED_FLUID\"}",
            "{\"mode\":\"WEIGHTED_FLUID\",\"firstFlowWeight\":0}",
            "{\"mode\":\"WEIGHTED_FLUID\",\"firstFlowWeight\":17}",
            "{\"mode\":\"WEIGHTED_FLUID\",\"firstFlowWeight\":\"2\"}",
            "{\"mode\":\"FLUID\",\"firstFlowWeight\":2}",
            "{\"mode\":\"WEIGHTED_FLUID\",\"firstFlowWeight\":2,\"chunkBytes\":1024}"}) {
            try { parse(bad);fail("Expected strict weight validation"); }
            catch (InvocationTargetException expected) { assertTrue(expected.getCause() instanceof IllegalArgumentException); }
        }
        SimulationParameters.realisticNetworkModel=false;
        try { parse("{\"mode\":\"WEIGHTED_FLUID\",\"firstFlowWeight\":2}");fail("Expected realistic network requirement"); }
        catch (InvocationTargetException expected) { assertTrue(expected.getCause() instanceof IllegalArgumentException); }
    }
    private static void parse(String json) throws Exception {
        var method=JsonConfigLoader.class.getDeclaredMethod("parseTransportProtocol",JsonObject.class);
        method.setAccessible(true);method.invoke(new JsonConfigLoader(),JsonParser.parseString(json).getAsJsonObject());
    }
    private static class Link extends NetworkLink {
        final Map<Integer,Double> clocks=new HashMap<>();
        Link(PureEdgeSim sim) { setSimulator(sim);sim.addEntity(this);setBandwidth(100); }
        TransferProgress admit(DefaultTask task) { var t=new TransferProgress(task,100,TransferProgress.Type.TASK);addTransfer(t);return t; }
        void step(double elapsed) { updateTransfersProgress(elapsed); }
        double clock(int id) { return clocks.get(id); }
        @Override protected void transferFinished(TransferProgress t) { transferProgressList.remove(t);clocks.put(t.getTask().getId(),getSimulation().clock()); }
    }
    private static class Admission extends SimEntity {
        final Link link;final int task;final double at;
        Admission(PureEdgeSim sim,Link link,int task,double at) { super(sim);this.link=link;this.task=task;this.at=at; }
        @Override protected void startInternal() { schedule(this,at,1); }
        @Override protected void processEvent(Event event) { link.admit(new DefaultTask(task)); }
        @Override protected void onSimulationEnd() {}
    }
}
