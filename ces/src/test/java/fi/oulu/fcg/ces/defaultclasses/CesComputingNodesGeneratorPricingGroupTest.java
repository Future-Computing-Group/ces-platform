package fi.oulu.fcg.ces.defaultclasses;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** Verifies topology-aware pricing groups for JSON configurations without explicit nodes. */
public class CesComputingNodesGeneratorPricingGroupTest {

    @Test
    public void centralizedGenerationUsesOneProviderGroupAndOneHead() {
        for (int index = 0; index < 4; index++) {
            assertEquals(0, CesComputingNodesGenerator.generatedClusterId("CENTRALIZED", index, 4));
            assertEquals(index == 0,
                    CesComputingNodesGenerator.generatedClusterHead("CENTRALIZED", index, 4));
        }
    }

    @Test
    public void decentralizedGenerationUsesOneProviderPerServer() {
        for (int index = 0; index < 4; index++) {
            assertEquals(index, CesComputingNodesGenerator.generatedClusterId("D", index, 4));
            assertTrue(CesComputingNodesGenerator.generatedClusterHead("D", index, 4));
        }
    }

    @Test
    public void unevenHybridGenerationHasExactlyOneHeadPerGroup() {
        int firstGroupHeads = 0;
        int secondGroupHeads = 0;
        for (int index = 0; index < 11; index++) {
            int cluster = CesComputingNodesGenerator.generatedClusterId("HYBRID", index, 11);
            boolean head = CesComputingNodesGenerator.generatedClusterHead("HYBRID", index, 11);
            if (cluster == 0 && head) {
                firstGroupHeads++;
            } else if (cluster == 1 && head) {
                secondGroupHeads++;
            }
        }

        assertEquals(1, firstGroupHeads);
        assertEquals(1, secondGroupHeads);
        assertTrue(CesComputingNodesGenerator.generatedClusterHead("H", 0, 11));
        assertTrue(CesComputingNodesGenerator.generatedClusterHead("H", 6, 11));
        assertFalse(CesComputingNodesGenerator.generatedClusterHead("H", 10, 11));
    }

    @Test(expected = IllegalArgumentException.class)
    public void generationRejectsOutOfRangeServerIndex() {
        CesComputingNodesGenerator.generatedClusterId("C", 2, 2);
    }
}
