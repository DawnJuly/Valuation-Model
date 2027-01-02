package cn.valuation;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.ByteArrayInputStream;
import java.util.zip.GZIPInputStream;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class SnapshotTest {
    private static final Path FILE = Path.of("../模型/数据/model.json");
    private static final ObjectMapper JSON = new ObjectMapper();

    @Test void klineServesSnapshotMarketFiles(@TempDir Path dir) throws Exception {
        var mvc = MockMvcBuilders.standaloneSetup(new Dashboard(dir.toString())).build();
        var path = Files.createDirectories(dir.resolve("采集/数据/采集缓存/kline")).resolve("600018.SH.json.gz");
        var payload = new byte[]{1,2,3};
        Files.write(path, payload);
        var first = mvc.perform(get("/api/kline/600018.SH")).andExpect(status().isOk())
                .andExpect(header().string("Content-Encoding", "gzip")).andExpect(content().bytes(payload))
                .andReturn().getResponse();
        var tag = first.getHeader("ETag");
        mvc.perform(get("/api/kline/600018.SH").header("If-None-Match", tag))
                .andExpect(status().isNotModified()).andExpect(content().bytes(new byte[0]));
        var replacement = Files.write(dir.resolve("replacement"), new byte[]{3,2,1});
        Files.setLastModifiedTime(replacement, Files.getLastModifiedTime(path));
        Files.move(replacement, path, StandardCopyOption.REPLACE_EXISTING);
        mvc.perform(get("/api/kline/600018.SH").header("If-None-Match", tag))
                .andExpect(status().isOk()).andExpect(content().bytes(new byte[]{3,2,1}));
        var stamp = Files.getLastModifiedTime(path);
        for (int i=4; i<14; i++) {
            byte[] changed = new byte[]{3, 2, (byte)i};
            Files.write(path, changed);
            Files.setLastModifiedTime(path, stamp);
            var response = mvc.perform(get("/api/kline/600018.SH").header("If-None-Match", tag))
                    .andExpect(status().isOk()).andExpect(content().bytes(changed)).andReturn().getResponse();
            tag = response.getHeader("ETag");
        }
        mvc.perform(get("/api/kline/000001.SZ")).andExpect(status().isNoContent());
        mvc.perform(get("/api/kline/830799.BJ")).andExpect(status().isNoContent());
        mvc.perform(get("/api/ex-rights")).andExpect(status().isNoContent());
        Files.write(path.resolveSibling("除权参考.json.gz"),payload);
        mvc.perform(get("/api/ex-rights")).andExpect(status().isOk())
                .andExpect(header().string("Content-Encoding", "gzip")).andExpect(content().bytes(payload));
        mvc.perform(get("/api/kline/model.json")).andExpect(status().isNotFound());
    }

    @Test void projectionAndConditionalGet() throws Exception {
        var mvc = MockMvcBuilders.standaloneSetup(new Dashboard("..")).build();
        var reply = mvc.perform(get("/api/model")).andExpect(status().isOk()).andReturn().getResponse();
        var result = JSON.readTree(reply.getContentAsByteArray());
        var raw = JSON.readTree(FILE.toFile());
        assertEquals(raw.path("asof"), result.get("asof"));
        assertEquals(raw.path("stocks").size(), result.get("stocks").size());
        int count = 0;
        for (int i = 0; i < result.get("stocks").size(); ++i) {
            var item = result.get("stocks").get(i);
            var src = raw.get("stocks").get(i);
            for (var field : List.of("code", "name", "full_rank", "global_rank", "selected", "score", "price", "central_gap", "em_pe", "em_pb",
                    "score_base", "bonus", "buyback_bonus", "leader_bonus", "ah_bonus", "penalty", "dividend_penalty",
                    "val_stress", "val_central_final", "val_recovery", "pe_pos", "pb_pos", "gross", "factor13",
                    "eligible", "eligibility_reasons", "period_status", "publication_hold", "dividend_window",
                    "rank", "pe_pos_source", "pb_pos_source"))
                if (src.has(field) && (src.path("publication_hold").asText("").isEmpty()
                        || !field.startsWith("val_") && !field.equals("central_gap")))
                    assertEquals(src.path(field), item.path(field), field);
            int j = 0;
            for (var h : raw.get("history")) if (h.get(0).equals(item.get("code"))) {
                var row = item.get("history").get(j++);
                assertEquals(h.get(2), row.get(0));
                assertEquals(h.get(3), row.get(1));
            }
            count += item.path("history").size();
            assertFalse(item.has("risk_inputs"));
        }
        assertEquals(raw.path("history").size(), count);
        mvc.perform(get("/api/model").header("If-None-Match", reply.getHeader("ETag")))
                .andExpect(status().isNotModified()).andExpect(content().bytes(new byte[0]));
        mvc.perform(get("/api/workbook")).andExpect(status().isOk())
                .andExpect(content().bytes(Files.readAllBytes(Path.of("../投资优先级与估值模型.xlsx"))));
        mvc.perform(get("/api/files/model.json")).andExpect(status().isNotFound());
    }

    @Test void downloadRequiresMatchingSnapshot(@TempDir Path dir) throws Exception {
        var model = dir.resolve("模型/数据/model.json");
        Files.createDirectories(model.getParent());
        Files.copy(FILE, model);
        var name = "投资优先级与估值模型.xlsx";
        var book = Files.copy(Path.of("..",name), dir.resolve(name));
        var mvc = MockMvcBuilders.standaloneSetup(new Dashboard(dir.toString())).build();
        mvc.perform(get("/api/workbook")).andExpect(status().isOk());
        var root = JSON.readTree(FILE.toFile());
        ((ObjectNode)root.get("stocks").get(0)).put("name","同日变更企业");
        JSON.writeValue(model.toFile(),root);
        mvc.perform(get("/api/model")).andExpect(status().isOk());
        mvc.perform(get("/api/workbook")).andExpect(status().isServiceUnavailable());
        Files.writeString(model,"{");
        mvc.perform(get("/api/workbook")).andExpect(status().isServiceUnavailable());
        Files.copy(FILE,model,StandardCopyOption.REPLACE_EXISTING);
        mvc.perform(get("/api/workbook")).andExpect(status().isOk());
        Files.writeString(book,"invalid");
        mvc.perform(get("/api/workbook")).andExpect(status().isServiceUnavailable());
    }

    @Test void gzipIsNegotiatedAndEquivalent() throws Exception {
        var mvc = MockMvcBuilders.standaloneSetup(new Dashboard("..")).build();
        var plain = mvc.perform(get("/api/model").header("Accept-Encoding", "br, gzip;q=0.000"))
                .andExpect(header().doesNotExist("Content-Encoding")).andReturn().getResponse();
        var encoded = mvc.perform(get("/api/model").header("Accept-Encoding", "br, GZIP;q=0.8"))
                .andExpect(header().string("Content-Encoding", "gzip"))
                .andExpect(header().string("Vary", "Accept-Encoding"))
                .andExpect(header().string("ETag", plain.getHeader("ETag"))).andReturn().getResponse();
        try (var input = new GZIPInputStream(new ByteArrayInputStream(encoded.getContentAsByteArray()))) {
            assertArrayEquals(plain.getContentAsByteArray(), input.readAllBytes());
        }
        mvc.perform(get("/api/model").header("Accept-Encoding", "gzip")
                        .header("If-None-Match", plain.getHeader("ETag")))
                .andExpect(status().isNotModified()).andExpect(content().bytes(new byte[0]));
    }

    @Test void holdMasksStaleValuesWithoutSuppressingOtherCompanies() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        var stock = (ObjectNode)root.path("stocks").get(0);
        for (var row:root.get("stocks")) if (!row.path("eligible").asBoolean()) {
            stock = (ObjectNode)row;
            break;
        }
        int affected=0;
        while(root.get("stocks").get(affected)!=stock) affected++;
        stock.put("period_status", "沿用上期").put("publication_hold", "财务数据待核")
                .put("selected", true).put("eligible", true).put("rank", 1).put("val_central_final", 999);
        stock.putArray("eligibility_reasons").add("财务数据待核");
        stock.putArray("dividend_window").add(2024).add(2025);
        var stocks = JSON.readTree(SnapshotStore.project(JSON.writeValueAsBytes(root)).bytes()).get("stocks");
        var held = stocks.get(affected);
        assertEquals("财务数据待核", held.get("publication_hold").asText());
        assertEquals("沿用上期", held.get("period_status").asText());
        assertFalse(held.get("selected").asBoolean());
        assertFalse(held.get("eligible").asBoolean());
        for (String field : List.of("global_rank","val_stress", "val_central_final", "val_recovery", "central_gap",
                "rank", "central_dcf", "terminal_share_equity_lo", "val_note", "valuation_conflict")) assertTrue(held.get(field).isNull(), field);
        assertEquals(root.path("stocks").size(), stocks.size());
        assertEquals(root.path("stocks").get(1).get("price"), stocks.get(1).get("price"));
        stock.put("publication_hold", false);
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
        stock.put("publication_hold", "").put("eligible", false);
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
    }

    @Test void everyCashFlowBridgeReconciles() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        int tested = 0;
        for (var row : root.get("stocks")) {
            if (!row.hasNonNull("central_dcf")) continue;
            var dcf = (com.fasterxml.jackson.databind.node.ObjectNode) row.get("central_dcf");
            double bridge = dcf.get("bridge").asDouble();
            dcf.put("bridge", bridge + 1);
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
            dcf.put("bridge", bridge);
            tested++;
        }
        assertTrue(tested > 0);
    }

    @Test void reloadAndRejectPartialWrites(@TempDir Path dir) throws Exception {
        Path copy = Files.copy(FILE, dir.resolve("model.json"));
        var store = new SnapshotStore(copy);
        var previous = store.current();
        assertSame(previous, store.current());
        Files.writeString(copy, "{");
        assertThrows(java.io.IOException.class, store::current);
        var root = JSON.readTree(FILE.toFile());
        var stock = (com.fasterxml.jackson.databind.node.ObjectNode) root.path("stocks").get(0);
        stock.put("full_rank", -1);
        JSON.writeValue(copy.toFile(), root);
        assertThrows(java.io.IOException.class, store::current);
        Files.writeString(copy, Files.readString(FILE).replace("中国平安", "临时测试股份"));
        assertNotEquals(previous.tag(), store.current().tag());
    }

    @Test void rejectsMixedVersionsAndRecovers(@TempDir Path dir) throws Exception {
        Path path = dir.resolve("模型/数据/model.json");
        Files.createDirectories(path.getParent());
        Files.copy(FILE, path);
        var mvc = MockMvcBuilders.standaloneSetup(new Dashboard(dir.toString())).build();
        var response = mvc.perform(get("/api/model")).andExpect(status().isOk()).andReturn().getResponse();
        var tag = response.getHeader("ETag");
        var root = JSON.readTree(FILE.toFile());
        var history = (com.fasterxml.jackson.databind.node.ArrayNode) root.get("history");
        var last = history.remove(history.size()-1);
        JSON.writeValue(path.toFile(), root);
        mvc.perform(get("/api/model").header("If-None-Match", tag)).andExpect(status().isServiceUnavailable());
        history.add(last);
        JSON.writeValue(path.toFile(), root);
        mvc.perform(get("/api/model").header("If-None-Match", tag)).andExpect(status().isNotModified());
    }

    @Test void rejectsInconsistentHistoryAndStockFields() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        var rows = (com.fasterxml.jackson.databind.node.ArrayNode) root.get("history");
        var last = (com.fasterxml.jackson.databind.node.ArrayNode) rows.get(rows.size()-1);
        var stock = (com.fasterxml.jackson.databind.node.ObjectNode) root.get("stocks").get(0);
        rows.add(last);
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
        rows.remove(rows.size()-1);
        var price = last.get(3);
        last.set(3, JSON.getNodeFactory().numberNode(price.asDouble()+1));
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
        last.set(3, price);
        for (var field : List.of("score", "price", "full_rank")) {
            var original = stock.get(field);
            stock.put(field, -0.5);
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
            stock.set(field, original);
        }
        last.set(2, JSON.getNodeFactory().textNode("2025-02-30"));
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
    }

    @Test void everyEligibleSectorRequiresValidEvidence() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        var sectors = new HashSet<String>();
        for (var node : root.get("stocks")) {
            var s = (ObjectNode) node;
            String sector = s.get("sector").asText();
            if (!s.path("eligible").asBoolean() || !sectors.add(sector)) continue;
            var invalid = new LinkedHashMap<String, Object>();
            invalid.put("market", 499.99);
            if (Set.of("银行","保险","证券").contains(sector)) invalid.put("financial_pass", false);
            else invalid.put("ocf_per_share", -0.01);
            invalid.put("income_review", true);
            invalid.put("notice", "2099-01-01");
            invalid.put("fair_plo", -1);
            invalid.put("val_central_final", s.get("fair_phi").asDouble()+1);
            invalid.put("price_status", "估值缺失");
            if (!Set.of("银行","保险","证券").contains(sector)) invalid.put("gross", 0.24999);
            for (var entry : invalid.entrySet()) {
                var old = s.replace(entry.getKey(), JSON.valueToTree(entry.getValue()));
                assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)),
                        sector + entry.getKey());
                s.set(entry.getKey(), old);
            }
        }
        assertFalse(sectors.isEmpty());
    }

    @Test void rejectsWrongFiscalYearOrCashEvenForNonSelectedCompanies() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        int year = Integer.parseInt(root.get("asof").asText().substring(0, 4));
        var random = new Random(37);
        var rows = root.get("stocks");
        for (int i=0; i<12; ++i) {
            var stock = (ObjectNode) rows.get(random.nextInt(rows.size()));
            var key = i%2 == 0 ? "div_year" : "div_cash";
            var old = stock.get(key);
            if (i%2 == 0) stock.put(key,year+random.nextInt(5));
            else stock.put(key,old.asDouble()+1+random.nextDouble());
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
            stock.set(key,old);
        }
    }

    @Test void publishedScoresMustReconcileEvenIfOrderIsUnchanged() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        var ids = (com.fasterxml.jackson.databind.node.ArrayNode)root.get("factor_ids");
        for (int i = 0; i < ids.size(); i++) {
            var old = ids.get(i);
            ids.set(i, ids.get((i + 1) % ids.size()));
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
            ids.set(i, old);
        }
        var keys = new ArrayList<>(List.of("score", "score_base", "weight_present", "penalty",
                "bonus", "ah_bonus", "buyback_bonus", "leader_bonus"));
        for (var id : ids) keys.add("factor" + id.asInt());
        for (int i = 0; i < keys.size(); i++) {
            var row = (ObjectNode)root.get("stocks").get(i % root.get("stocks").size());
            var key = keys.get(i);
            var old = row.get(key);
            row.put(key, row.path(key).asDouble() + 0.001);
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)), key);
            row.set(key, old);
        }
        SnapshotStore.project(JSON.writeValueAsBytes(root));
    }

    @Test void rejectsAnySwappedRanks() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        var rows = root.get("stocks");
        for (int i : List.of(0, 1, rows.size()/2, rows.size()-2)) {
            var a = (com.fasterxml.jackson.databind.node.ObjectNode)rows.get(i);
            var b = (com.fasterxml.jackson.databind.node.ObjectNode)rows.get(i+1);
            var x=a.get("full_rank");
            var y=b.get("full_rank");
            a.set("full_rank",y);
            b.set("full_rank",x);
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
            a.set("full_rank",x);
            b.set("full_rank",y);
        }
    }

    @Test void rejectsWrongPoolRanksEvenWhenFullOrderIsIntact() throws Exception {
        var root = JSON.readTree(FILE.toFile());
        var selected = new ArrayList<ObjectNode>();
        for (var s:root.get("stocks"))
            if (s.get("selected").asBoolean()) selected.add((ObjectNode)s);
        selected.sort(Comparator.comparingInt(s->s.get("global_rank").asInt()));
        var first = selected.get(0);
        var last = selected.get(selected.size()-1);
        for (String k : List.of("global_rank","rank","eligible","selected","div_yield","dividend_quality_label")) {
            var old = first.remove(k);
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)), k);
            first.set(k,old);
        }
        last.put("global_rank",1);
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
        first.put("global_rank",selected.size());
        assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
        first.put("global_rank",1);
        last.put("global_rank",selected.size());
        for (var s:root.get("stocks")) if (!s.get("selected").asBoolean()) {
            ((ObjectNode)s).put("global_rank",selected.size()+1);
            assertThrows(java.io.IOException.class, () -> SnapshotStore.project(JSON.writeValueAsBytes(root)));
            ((ObjectNode)s).remove("global_rank");
            break;
        }
        SnapshotStore.project(JSON.writeValueAsBytes(root));
    }

    @Test void profileSameProjection() throws Exception {
        if (!Boolean.getBoolean("bench")) return;
        var store = new SnapshotStore(FILE);
        long[] cold = new long[70], warm = new long[70];
        var expected = store.current();
        for (int i = -15; i < cold.length; i++) {
            long start = System.nanoTime();
            var data = SnapshotStore.project(Files.readAllBytes(FILE));
            long split = System.nanoTime();
            var reused = store.current();
            long end = System.nanoTime();
            assertArrayEquals(expected.bytes(), data.bytes());
            assertSame(expected, reused);
            if (i >= 0) { cold[i] = split-start; warm[i] = end-split; }
        }
        Arrays.sort(cold);
        Arrays.sort(warm);
        System.out.printf("Projection median %.4f -> %.4f ms, %.1fx, %d -> %d bytes%n",
                cold[35]/1e6, warm[35]/1e6, 1.0*cold[35]/warm[35], Files.size(FILE), expected.bytes().length);
    }

    @Test void assetsArePrecompressedAndRevalidated() throws Exception {
        Path assets = Path.of("前端/dist/assets");
        org.junit.jupiter.api.Assumptions.assumeTrue(Files.isDirectory(assets));
        Path bundle;
        try (var files = Files.list(assets)) {
            bundle = files.filter(p -> p.getFileName().toString().endsWith(".js")).findFirst().orElse(null);
        }
        org.junit.jupiter.api.Assumptions.assumeTrue(bundle != null);
        String name = bundle.getFileName().toString();
        byte[] raw = Files.readAllBytes(bundle);
        var mvc = MockMvcBuilders.standaloneSetup(new Dashboard("..")).build();
        var plain = mvc.perform(get("/assets/" + name)).andExpect(status().isOk())
                .andExpect(header().string("Cache-Control", org.hamcrest.Matchers.containsString("max-age=31536000")))
                .andExpect(header().string("Vary", "Accept-Encoding")).andReturn().getResponse();
        assertArrayEquals(raw, plain.getContentAsByteArray());
        String tag = plain.getHeader("ETag");
        assertNotNull(tag);
        mvc.perform(get("/assets/" + name).header("Accept-Encoding", "gzip").header("If-None-Match", tag))
                .andExpect(status().isNotModified()).andExpect(content().bytes(new byte[0]));
        var encoded = mvc.perform(get("/assets/" + name).header("Accept-Encoding", "gzip"))
                .andExpect(status().isOk()).andExpect(header().string("Content-Encoding", "gzip"))
                .andExpect(header().string("ETag", tag)).andReturn().getResponse();
        try (var input = new GZIPInputStream(new ByteArrayInputStream(encoded.getContentAsByteArray()))) {
            assertArrayEquals(raw, input.readAllBytes());
        }
        mvc.perform(get("/assets/missing-" + name)).andExpect(status().isNotFound());
        mvc.perform(get("/assets/..%2Findex.html")).andExpect(status().isNotFound());
    }
}
