package fi.oulu.fcg.ces.helpers;

import static org.junit.Assert.assertEquals;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import org.junit.Test;
import com.google.gson.GsonBuilder;
import fi.oulu.fcg.ces.economics.ProviderEconomics;

/** Numerical equation cases evaluated through production accounting methods. */
public class ScientificAssuranceReportTest {
    private final List<Map<String, Object>> rows = new ArrayList<>();

    private void check(String equation, String inputs, String unit, double expected, double observed) {
        double tolerance = 1e-12;
        rows.add(Map.of("equation", equation, "inputs", inputs, "unit", unit,
                "expected", expected, "observed", observed,
                "absoluteError", Math.abs(expected - observed), "tolerance", tolerance));
        assertEquals(equation, expected, observed, tolerance);
    }

    @Test
    public void exportsIndependentClosedFormCases() throws Exception {
        ProviderEconomics economics = new ProviderEconomics(
                "USD", 0.2, 1.2, 2.0, 0.5, 0.02, 0.08, 0.25, 0.1, 2.0);
        check("contract", "action=0.25, maximum USD/GI=2, work MI=2000", "USD",
                1.0, economics.contractedCharge(.25, 2000));
        check("facility-energy", "1000 W, 3600 s, PUE=1.2", "kWh",
                1.2, economics.facilityEnergyKWh(1000, 3600));
        check("electricity-cost", "1.2 kWh at USD 0.20/kWh", "USD",
                .24, economics.energyCost(1.2));
        check("network-cost", "1 decimal GB ingress and egress, tariffs 0.02 and 0.08", "USD",
                .1, economics.networkCost(8e9, 8e9));
        check("infrastructure-cost", "5 Edge servers for 3600 s at USD 0.1/server-hour", "USD",
                .5, economics.infrastructureCost(false, 5, 3600));
        check("sla-penalty", "USD 3 failed contract, penalty fraction=0.25", "USD",
                .75, economics.slaPenalty(3));
        check("carbon", "1000 Wh IT, PUE=1.5, 400 gCO2/kWh", "gCO2",
                600, OperationalCarbonAccounting.emissionsGco2(1000, 1.5, 400));
        check("carbon-rate", "50 gCO2 over 900 seconds", "gCO2/hour",
                200, OperationalCarbonAccounting.rateGco2PerHour(50, 900));
        check("metered-horizon", "arrival horizon=12, final outcome=17", "seconds",
                17, OperationalCarbonAccounting.meteredHorizonSeconds(12, 17));
        PricingSlotAccounting ledger = new PricingSlotAccounting(
                3, 3000, 1, 1, 1, 1000, 2000, 2, .1, .2, .02, .04, .1, .5, .25);
        check("resolved-count", "one success, one failure, one censored", "tasks", 3, ledger.resolvedTasks());
        check("total-cost", "compute=.02, idle=.04, network=.1, infrastructure=.5, SLA=.25", "USD",
                .91, ledger.totalCost());
        check("net-profit", "revenue=2, independently summed costs=.91", "USD",
                1.09, ledger.netProfit());
        String output = System.getProperty("ces.assurance.output");
        if (output != null) {
            Path destination = Path.of(output);
            Files.createDirectories(destination.getParent());
            Files.writeString(destination, new GsonBuilder().setPrettyPrinting().create().toJson(
                    Map.of("schema", "ces-equation-verification/v1", "cases", rows,
                           "passed", true, "scope", "analytical verification; no physical energy claim")),
                    StandardOpenOption.CREATE_NEW);
        }
    }
}
