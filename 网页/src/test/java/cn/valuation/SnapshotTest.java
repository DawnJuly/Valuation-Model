package cn.valuation;

import com.fasterxml.jackson.databind.*;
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
            for (var field : List.of("code", "name", "full_rank", "selected", "score", "price", "fair_gap",
                    "val_stress", "val_central_final", "val_recovery", "pe_pos", "pb_pos", "gross", "factor13"))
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
}
