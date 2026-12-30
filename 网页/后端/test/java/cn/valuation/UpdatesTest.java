package cn.valuation;

import java.nio.file.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

class UpdatesTest {
    private static final String HOST = "127.0.0.1:8765";
    private static final String PATH = "/api/updates/";
    private static final String HEADER = "X-Valuation-Update";

    @Test void localOnlyAndFixedTasks(@TempDir Path dir) throws Exception {
        var mvc = MockMvcBuilders.standaloneSetup(new Updates(dir.toString(),"unused")).build();
        mvc.perform(get("/api/updates")).andExpect(jsonPath("$.state").value("idle"));
        mvc.perform(post(PATH+"anything")).andExpect(status().isNotFound());
        mvc.perform(post(PATH+"market").header("Host", HOST).header("Origin","http://"+HOST))
                .andExpect(status().isForbidden());
        mvc.perform(post(PATH+"reports").header("Host", HOST).header("Origin","http://other.invalid").header(HEADER,"1"))
                .andExpect(status().isForbidden());
        assertFalse(Files.exists(dir.resolve("网页/.cache/update.log")));
    }

    @Test void runsInBackgroundAndSerializesUpdates(@TempDir Path dir) throws Exception {
        var script = dir.resolve("采集/代码/dashboard_update.py");
        Files.createDirectories(script.getParent());
        Files.writeString(script, """
                import sys, time
                print('@@43|正在处理')
                time.sleep(.5)
                if sys.argv[1] == 'market':
                    print('@@100|更新成功')
                else:
                    print('@@-1|数据不完整')
                    sys.exit(1)
                """);
        var python = Path.of(".venv/Scripts/python.exe").toAbsolutePath();
        var controller = new Updates(dir.toString(), Files.isRegularFile(python) ? python.toString() : "python");
        var mvc = MockMvcBuilders.standaloneSetup(controller).build();
        for (var kind : new String[]{"market","reports"}) {
            mvc.perform(post(PATH+kind).header("Host",HOST).header("Origin","http://"+HOST).header(HEADER,"1"))
                    .andExpect(status().isAccepted()).andExpect(jsonPath("$.kind").value(kind));
            mvc.perform(post(PATH+"market").header("Host",HOST).header("Origin","http://"+HOST).header(HEADER,"1"))
                    .andExpect(status().isConflict());
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(8);
            while ("running".equals(controller.status().getBody().state()) && System.nanoTime()<deadline)
                Thread.sleep(20);
            var job = controller.status().getBody();
            assertEquals(kind.equals("market") ? "success" : "failed",job.state());
            assertEquals(kind.equals("market") ? "更新成功" : "数据不完整",job.message());
        }
    }
    @Test void cancellationIsBoundToTheCurrentRunAndCannotInterruptPublish(@TempDir Path dir) throws Exception {
        var script = dir.resolve("采集/代码/dashboard_update.py");
        Files.createDirectories(script.getParent());
        Files.writeString(script, """
                import os, sys, time
                from pathlib import Path
                flag = Path(os.environ['VALUATION_DECISION'])
                if sys.argv[1]=='reports':
                    print('@@43|检查中')
                    for i in range(250):
                        if flag.exists():
                            print('@@72|并发输出')
                            time.sleep(0.15)
                            sys.exit(130)
                        time.sleep(0.02)
                else:
                    flag.touch(exist_ok=False)
                    print('@@96|正在发布')
                    time.sleep(.5)
                print('@@100|成功')
                """);
        var python = Path.of(".venv/Scripts/python.exe").toAbsolutePath();
        var service = new Updates(dir.toString(), Files.isRegularFile(python) ? python.toString() : "python");
        var mvc = MockMvcBuilders.standaloneSetup(service).build();
        for (String kind : new String[]{"reports","market"}) {
            mvc.perform(post(PATH+kind).header("Host", HOST).header("Origin","http://"+HOST).header(HEADER,"1"))
                    .andExpect(status().isAccepted());
            long deadline = System.nanoTime()+TimeUnit.SECONDS.toNanos(8);
            while (service.status().getBody().percent()==0 && System.nanoTime()<deadline) Thread.sleep(10);
            var cur = service.status().getBody();
            assertEquals(kind.equals("reports")?43:96,cur.percent());
            String endpoint = PATH+"cancel?startedAt=";
            mvc.perform(post(endpoint+cur.startedAt())).andExpect(status().isForbidden());
            mvc.perform(post(endpoint+(cur.startedAt()-1)).header("Host",HOST)
                    .header("Origin","http://"+HOST).header(HEADER,"1")).andExpect(status().isConflict());
            var result = mvc.perform(post(endpoint+cur.startedAt()).header("Host",HOST)
                    .header("Origin","http://"+HOST).header(HEADER,"1"));
            if (kind.equals("reports")) {
                result.andExpect(status().isAccepted()).andExpect(jsonPath("$.state").value("cancelling"));
                mvc.perform(post(PATH+"market").header("Host",HOST).header("Origin","http://"+HOST)
                        .header(HEADER,"1")).andExpect(status().isConflict());
            } else result.andExpect(status().isConflict());
            while (java.util.Set.of("running","cancelling").contains(service.status().getBody().state())
                    && System.nanoTime()<deadline) Thread.sleep(10);
            var done=service.status().getBody();
            assertEquals(kind.equals("reports")?"cancelled":"success",done.state());
            assertEquals(kind.equals("reports")?43:100,done.percent());
        }
    }
}
