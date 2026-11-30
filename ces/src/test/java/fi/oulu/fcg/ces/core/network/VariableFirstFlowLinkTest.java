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
import fi.oulu.fcg.ces.extensions.network.FirstFlowWeightProfile;
import fi.oulu.fcg.ces.core.scenariomanager.SimulationParameters;
import fi.oulu.fcg.ces.core.simulationengine.Event;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationengine.SimEntity;
import fi.oulu.fcg.ces.core.taskgenerator.DefaultTask;
import fi.oulu.fcg.ces.helpers.JsonConfigLoader;

/** Seeded causal variability and the same physical accounting boundaries. */
public class VariableFirstFlowLinkTest {
    private String oldMode;
    private boolean oldRealistic;
    private double oldStep;
    private FirstFlowWeightProfile oldProfile;
    @Before public void setup() {
        oldMode=CesSimulationParameters.networkServiceDiscipline;
        oldProfile=CesSimulationParameters.networkFirstFlowWeightProfile;
        oldRealistic=SimulationParameters.realisticNetworkModel;
        oldStep=SimulationParameters.networkUpdateInterval;
        CesSimulationParameters.networkServiceDiscipline="VARIABLE_WEIGHTED_FLUID";
        CesSimulationParameters.networkFirstFlowWeightProfile=new FirstFlowWeightProfile(new double[]{1.25,2,2,4},77);
        SimulationParameters.realisticNetworkModel=true;
        SimulationParameters.networkUpdateInterval=.0001;
    }
    @After public void restore() {
        CesSimulationParameters.networkServiceDiscipline=oldMode;
        CesSimulationParameters.networkFirstFlowWeightProfile=oldProfile;
        SimulationParameters.realisticNetworkModel=oldRealistic;
        SimulationParameters.networkUpdateInterval=oldStep;
    }
    @Test public void defensiveProfileAndSeededReplayPreserveEmpiricalFrequencies() {
        double[] bank={1,2,2,4};var a=new FirstFlowWeightProfile(bank,5);
        var b=new FirstFlowWeightProfile(bank,5);bank[0]=16;
        int two=0,differentSeed=0;var c=new FirstFlowWeightProfile(new double[]{1,2,2,4},6);
        for (int i=0;i<2000;i++) {
            double w=a.draw(41,i);assertEquals(w,b.draw(41,i),0);
            assertTrue(w==1 || w==2 || w==4);
            if (w==2) two++;
            if (w!=c.draw(41,i)) differentSeed++;
        }
        assertTrue(two>900 && two<1100);assertTrue(differentSeed>500);
    }
    @Test public void isolatedBusyPeriodStillDrawsAndNextPeriodResets() {
        var profile=CesSimulationParameters.networkFirstFlowWeightProfile;
        PureEdgeSim sim=new PureEdgeSim();Link link=new Link(sim);
        link.admit(1);new Admission(sim,link,2,5);new Admission(sim,link,3,5);sim.start();
        assertEquals(2,link.getServiceBusyPeriods());
        assertEquals(profile.draw(41,1),link.getBusyPeriodFirstFlowWeight(),0);
        assertEquals(1,link.clocks.get(1),.0005);
        assertEquals(6+1/profile.draw(41,1),link.clocks.get(2),.0005);
        assertEquals(7,link.clocks.get(3),.0005);
    }
    @Test public void progressConservesCapacityAndAuditReadsDoNotResample() {
        Link link=new Link(new PureEdgeSim());var a=link.admit(1);var b=link.admit(2);
        double weight=link.getBusyPeriodFirstFlowWeight();link.step(.1);
        assertEquals(100,a.getCurrentBandwidth()+b.getCurrentBandwidth(),1e-12);
        assertEquals(weight,a.getCurrentBandwidth()/b.getCurrentBandwidth(),1e-12);
        assertEquals(10,200-a.getRemainingFileSize()-b.getRemainingFileSize(),1e-10);
        assertEquals(weight,link.getBusyPeriodFirstFlowWeight(),0);
        assertEquals(1,link.getServiceBusyPeriods());
    }
    @Test public void futureArrivalDoesNotChooseFirstWeightOrBoostSuccessor() {
        CesSimulationParameters.networkFirstFlowWeightProfile=new FirstFlowWeightProfile(new double[]{2},9);
        PureEdgeSim sim=new PureEdgeSim();Link link=new Link(sim);
        link.admit(1);link.admit(2);new Admission(sim,link,3,1.6);sim.start();
        assertEquals(1,link.getServiceBusyPeriods());
        assertEquals(1.5,link.clocks.get(1),.0005);
        assertEquals(2.4,link.clocks.get(2),.0005);
        assertEquals(3,link.clocks.get(3),.0005);
    }
    @Test public void invalidProfilesFailBeforeService() {
        for (double[] bank:new double[][]{{},{0},{17},{Double.NaN},{Double.POSITIVE_INFINITY}}) {
            try { new FirstFlowWeightProfile(bank,0);fail("Expected invalid bank rejection"); }
            catch (IllegalArgumentException expected) { }
        }
        try { new FirstFlowWeightProfile(new double[]{2},-1);fail("Expected negative seed rejection"); }
        catch (IllegalArgumentException expected) { }
        try { FirstFlowWeightProfile.NONE.draw(1,0);fail("Expected missing profile rejection"); }
        catch (IllegalStateException expected) { }
    }
    @Test public void parserRejectsAmbiguousBanksAndInexactSeeds() throws Exception {
        parse("{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[1,2,2.5],\"serviceSeed\":9}");
        assertTrue(CesSimulationParameters.networkFirstFlowWeightProfile.isEnabled());
        for (String bad:new String[]{
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2]}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[],\"serviceSeed\":1}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[\"2\"],\"serviceSeed\":1}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[0],\"serviceSeed\":1}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":-1}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":1.5}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":9223372036854775808}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":\"1\"}",
            "{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":1,\"firstFlowWeight\":2}",
            "{\"mode\":\"FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":1}"}) {
            try { parse(bad);fail("Expected strict variable-service configuration rejection"); }
            catch (InvocationTargetException expected) { assertTrue(expected.getCause() instanceof IllegalArgumentException); }
        }
        SimulationParameters.realisticNetworkModel=false;
        try { parse("{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[2],\"serviceSeed\":1}");fail("Expected realistic-network requirement"); }
        catch (InvocationTargetException expected) { assertTrue(expected.getCause() instanceof IllegalArgumentException); }
    }
    @Test public void loadingAnotherConfigurationClearsTheEmpiricalProfile() {
        var loader=new JsonConfigLoader();
        loader.loadFromString("{\"network\":{\"transportProtocol\":{\"mode\":\"VARIABLE_WEIGHTED_FLUID\",\"firstFlowWeights\":[1.5,2.5],\"serviceSeed\":8}}}");
        assertTrue(CesSimulationParameters.networkFirstFlowWeightProfile.isEnabled());
        loader.loadFromString("{}");
        assertEquals("FLUID",CesSimulationParameters.networkServiceDiscipline);
        assertFalse(CesSimulationParameters.networkFirstFlowWeightProfile.isEnabled());
        assertEquals(0,CesSimulationParameters.tcpInitialCongestionWindowBytes);
    }
    private static void parse(String json) throws Exception {
        var method=JsonConfigLoader.class.getDeclaredMethod("parseTransportProtocol",JsonObject.class);
        method.setAccessible(true);method.invoke(new JsonConfigLoader(),JsonParser.parseString(json).getAsJsonObject());
    }
    private static class Link extends NetworkLink {
        final Map<Integer,Double> clocks=new HashMap<>();
        Link(PureEdgeSim sim) {setSimulator(sim);sim.addEntity(this);setId(41);setBandwidth(100);}
        TransferProgress admit(int id) {var t=new TransferProgress(new DefaultTask(id),100,TransferProgress.Type.TASK);addTransfer(t);return t;}
        void step(double seconds) {updateTransfersProgress(seconds);}
        @Override protected void transferFinished(TransferProgress t) {transferProgressList.remove(t);clocks.put(t.getTask().getId(),getSimulation().clock());}
    }
    private static class Admission extends SimEntity {
        final Link link;final int task;final double at;
        Admission(PureEdgeSim sim,Link link,int task,double at) {super(sim);this.link=link;this.task=task;this.at=at;}
        @Override protected void startInternal() {schedule(this,at,1);}
        @Override protected void processEvent(Event event) {link.admit(task);}
        @Override protected void onSimulationEnd() {}
    }
}
