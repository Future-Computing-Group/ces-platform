package fi.oulu.fcg.ces.core.network;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertSame;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.jgrapht.GraphPath;
import org.jgrapht.alg.shortestpath.DijkstraShortestPath;
import org.junit.Test;

import fi.oulu.fcg.ces.core.datacentersmanager.ComputingNode;
import fi.oulu.fcg.ces.core.datacentersmanager.DefaultComputingNode;
import fi.oulu.fcg.ces.core.network.NetworkLink.NetworkLinkTypes;
import fi.oulu.fcg.ces.core.scenariomanager.Scenario;
import fi.oulu.fcg.ces.core.simulationengine.PureEdgeSim;
import fi.oulu.fcg.ces.core.simulationmanager.DefaultSimulationManager;
import fi.oulu.fcg.ces.core.simulationmanager.SimLog;

public class InfrastructureGraphPathPrecomputationTest {
    private static Scenario scenario() {
        return new Scenario(1, 0, 0) {
            @Override public String getStringOrchAlgorithm() { return "CENTRALIZED"; }
            @Override public String getStringOrchArchitecture() { return "EDGE_ONLY"; }
        };
    }

    private static DefaultSimulationManager manager() {
        return new DefaultSimulationManager(
                new SimLog("path-precompute-test", false), new PureEdgeSim(), 1, 1, scenario());
    }

    private static ComputingNode node(DefaultSimulationManager manager) {
        return new DefaultComputingNode(manager, 1_000, 1, 10_000, 4_096);
    }

    private static NetworkLink link(
            InfrastructureGraph graph,
            DefaultSimulationManager manager,
            ComputingNode from,
            ComputingNode to,
            double weight) {
        NetworkLink link = new NetworkLink(from, to, manager, NetworkLinkTypes.MAN);
        link.setLatency(weight);
        graph.addLink(link);
        return link;
    }

    @Test
    public void singleSourcePrecomputationMatchesLegacyPairwiseDijkstraExactly() {
        DefaultSimulationManager manager = manager();
        InfrastructureGraph graph = new InfrastructureGraph();
        ComputingNode a = node(manager);
        ComputingNode b = node(manager);
        ComputingNode c = node(manager);
        ComputingNode d = node(manager);
        ComputingNode unreachable = node(manager);
        link(graph, manager, a, b, 1.0);
        link(graph, manager, b, c, 2.0);
        link(graph, manager, a, c, 10.0);
        link(graph, manager, c, d, 3.0);
        link(graph, manager, b, d, 20.0);
        graph.getGraph().addVertex(unreachable);
        List<ComputingNode> endpoints = List.of(a, b, c, d, unreachable);

        Map<Long, GraphPath<ComputingNode, NetworkLink>> legacy = new LinkedHashMap<>();
        for (ComputingNode from : endpoints) {
            for (ComputingNode to : endpoints) {
                if (from == to) continue;
                GraphPath<ComputingNode, NetworkLink> path =
                        new DijkstraShortestPath<>(graph.getGraph()).getPath(from, to);
                if (path != null) legacy.put(graph.getUniqueId(from.getId(), to.getId()), path);
            }
        }

        graph.savePathsToMap(endpoints);

        assertEquals(legacy.keySet(), graph.getPathsMap().keySet());
        for (Map.Entry<Long, GraphPath<ComputingNode, NetworkLink>> entry : legacy.entrySet()) {
            GraphPath<ComputingNode, NetworkLink> actual = graph.getPathsMap().get(entry.getKey());
            GraphPath<ComputingNode, NetworkLink> expected = entry.getValue();
            assertEquals(expected.getWeight(), actual.getWeight(), 0.0);
            assertEquals(expected.getEdgeList().size(), actual.getEdgeList().size());
            for (int index = 0; index < expected.getEdgeList().size(); index++) {
                assertSame(expected.getEdgeList().get(index), actual.getEdgeList().get(index));
            }
        }
        assertNull(graph.getPathsMap().get(graph.getUniqueId(a.getId(), unreachable.getId())));
    }
}
