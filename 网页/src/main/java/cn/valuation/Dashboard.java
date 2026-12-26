package cn.valuation;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.core.io.FileSystemResource;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@SpringBootApplication
@RestController
public class Dashboard {
    private final SnapshotStore store;
    private final Path workbook;

    public Dashboard(@Value("${valuation.root}") String root) {
        Path base = Path.of(root).toAbsolutePath().normalize();
        store = new SnapshotStore(base.resolve("模型/数据/model.json"));
        workbook = base.resolve("投资优先级与估值模型.xlsx");
    }

    public static void main(String[] args) {
        SpringApplication.run(Dashboard.class, args);
    }

    @GetMapping("/api/model")
    ResponseEntity<byte[]> model() {
        try {
            var data = store.current();
            return ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON)
                    .cacheControl(CacheControl.noCache()).eTag(data.tag()).body(data.bytes());
        } catch (IOException | IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "估值快照不可用", e);
        }
    }

    @GetMapping("/api/workbook")
    ResponseEntity<FileSystemResource> workbook() {
        if (!Files.isRegularFile(workbook)) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var name = ContentDisposition.attachment()
                .filename(workbook.getFileName().toString(), StandardCharsets.UTF_8).build();
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .header(HttpHeaders.CONTENT_DISPOSITION, name.toString())
                .contentType(MediaType.parseMediaType("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
                .body(new FileSystemResource(workbook));
    }
}
