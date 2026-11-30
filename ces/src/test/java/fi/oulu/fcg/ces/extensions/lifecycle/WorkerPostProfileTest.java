package fi.oulu.fcg.ces.extensions.lifecycle;

import com.google.gson.*;
import org.junit.Test;
import static org.junit.Assert.*;

public class WorkerPostProfileTest {
    static JsonObject profile() {
        return JsonParser.parseString("{\"first\":{\"mode\":\"FIXED\",\"seconds\":0.4},\"later\":[{\"lowerSeconds\":0,\"upperSeconds\":0.5,\"delay\":{\"mode\":\"FIXED\",\"seconds\":0.1}},{\"lowerSeconds\":0.5,\"upperSeconds\":10,\"delay\":{\"mode\":\"EMPIRICAL\",\"seconds\":[0.2,0.3],\"seed\":42}}]}").getAsJsonObject();
    }
    @Test public void selectsCausalCategoriesAndRejectsUnsupportedAges() {
        var p=WorkerPostProfile.parse(profile());
        assertEquals(.4,p.sample(true,Double.NaN,"edge",0,1).seconds(),0);
        assertEquals("first",p.sample(true,Double.NaN,"edge",0,1).category());
        assertEquals(.1,p.sample(false,.499,"edge",0,1).seconds(),0);
        assertEquals("age-1",p.sample(false,.5,"edge",0,1).category());
        for(int id=0;id<50;id++) assertEquals(p.sample(false,10,"edge",1,id),p.sample(false,10,"edge",1,id));
        for(double age:new double[]{-1,10.01,Double.NaN}) {
            try {p.sample(false,age,"edge",0,1);fail();} catch(IllegalArgumentException expected){}
        }
        var o=profile();o.getAsJsonArray("later").get(1).getAsJsonObject().addProperty("lowerSeconds",.6);
        try {WorkerPostProfile.parse(o);fail();} catch(IllegalArgumentException expected){}
    }
}
