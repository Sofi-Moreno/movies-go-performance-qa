package com.backend.moviesgo;

import com.backend.moviesgo.controller.BuyerController;
import com.backend.moviesgo.controller.MovieController;
import com.backend.moviesgo.model.*;
import com.backend.moviesgo.services.CatalogService;
import com.backend.moviesgo.services.JsonService;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.web.client.RestTemplateBuilder;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;

import static org.junit.jupiter.api.Assertions.*;

@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
public class PerformanceWhiteBoxTest {

    private static final Path MOVIES_JSON = Path.of("src/main/java/com/backend/moviesgo/json/movies.json");
    private static final Path BUYERS_JSON = Path.of("src/main/java/com/backend/moviesgo/json/buyers.json");

    private byte[] backupMovies;
    private byte[] backupBuyers;

    @BeforeEach
    void backupJsonFiles() throws Exception {
        if (Files.exists(MOVIES_JSON)) {
            backupMovies = Files.readAllBytes(MOVIES_JSON);
        }
        if (Files.exists(BUYERS_JSON)) {
            backupBuyers = Files.readAllBytes(BUYERS_JSON);
        }
    }

    @AfterEach
    void restoreJsonFiles() throws Exception {
        if (backupMovies != null) {
            Files.write(MOVIES_JSON, backupMovies);
        }
        if (backupBuyers != null) {
            Files.write(BUYERS_JSON, backupBuyers);
        }
    }

    private Movie buildSampleMovie(String id, String title, String genre, String stock) {
        Movie m = new Movie();
        m.imdbID = id;
        m.title = title;
        m.genre = new String[]{genre, "Drama"};
        m.reviews = new HashSet<>();
        m.rating = "8.5";
        m.released = "2024";
        m.poster = "N/A";
        m.plot = "Test plot";
        m.price = "10";
        m.stock = stock;
        return m;
    }

    /**
     * CP-CB-02 (Utilización de Recursos):
     * Evalúa serialización completa en JsonService.guardar() para 10, 100 y 500 objetos.
     */
    @Test
    @Order(1)
    @DisplayName("CP-CB-02: Costo de I/O y tamaño en disco en JsonService.guardar()")
    void testJsonServiceWriteResourceUtilization(@TempDir Path tempDir) {
        int[] volumes = {10, 100, 500};

        for (int size : volumes) {
            File targetFile = tempDir.resolve("movies_" + size + ".json").toFile();
            JsonService<Movie> jsonService = new JsonService<>(targetFile.getAbsolutePath(), Movie.class);

            List<Movie> batch = new ArrayList<>();
            for (int i = 0; i < size; i++) {
                batch.add(buildSampleMovie("tt000" + i, "Movie " + i, "Action", "20"));
            }

            long startNs = System.nanoTime();
            jsonService.guardar(batch);
            long elapsedMs = (System.nanoTime() - startNs) / 1_000_000;

            assertTrue(targetFile.exists(), "El archivo JSON debe crearse en disco");
            long bytesWritten = targetFile.length();
            System.out.printf("[CP-CB-02] Volumen=%d | Tiempo I/O=%d ms | Bytes=%d%n", size, elapsedMs, bytesWritten);

            assertTrue(bytesWritten > 0, "Debe escribir bytes en disco");
            assertTrue(elapsedMs < 2000, "La escritura completa no debe exceder 2000 ms");
        }
    }

    /**
     * CP-CB-03 (Utilización de Recursos):
     * Evalúa reconstrucción en memoria en CatalogService.refresh() sin duplicar géneros ni fugas.
     */
    @Test
    @Order(2)
    @DisplayName("CP-CB-03: Reconstrucción de colecciones en CatalogService.refresh()")
    void testCatalogServiceRefreshMemoryAndTime() {
        CatalogService catalogService = new CatalogService();

        long startNs = System.nanoTime();
        for (int i = 0; i < 20; i++) {
            catalogService.refresh();
        }
        long avgMs = ((System.nanoTime() - startNs) / 1_000_000) / 20;

        System.out.printf("[CP-CB-03] Tiempo promedio refresh()=%d ms | Géneros=%d%n", avgMs, catalogService.genres.size());
        assertTrue(catalogService.genres.contains("All"), "Debe mantener el género base 'All'");
        assertTrue(avgMs < 150, "Cada recarga de catálogo debe tomar menos de 150 ms");
    }

    /**
     * CP-CB-04 (Comportamiento Temporal):
     * Evalúa las dos ramas internas de getMoviesBySearch (genre == 'all' vs filtro específico).
     */
    @Test
    @Order(3)
    @DisplayName("CP-CB-04: Latencia de filtrado interno en CatalogService.getMoviesBySearch()")
    void testCatalogSearchBranchesTemporalBehavior() {
        CatalogService catalogService = new CatalogService();
        catalogService.catalog.clear();
        for (int i = 0; i < 300; i++) {
            String g = (i % 2 == 0) ? "Action" : "Comedy";
            catalogService.catalog.add(buildSampleMovie("tt99" + i, "Star Adventure " + i, g, "10"));
        }

        // Rama 1: genre = "all"
        long t1 = System.nanoTime();
        ArrayList<Movie> resAll = catalogService.getMoviesBySearch("star", "all");
        long elapsedAllUs = (System.nanoTime() - t1) / 1_000;

        // Rama 2: genre = "ACTION" (doble filtro insensible a mayúsculas)
        long t2 = System.nanoTime();
        ArrayList<Movie> resGenre = catalogService.getMoviesBySearch("star", "ACTION");
        long elapsedGenreUs = (System.nanoTime() - t2) / 1_000;

        System.out.printf("[CP-CB-04] Rama 'all'=%d us (%d hits) | Rama 'ACTION'=%d us (%d hits)%n",
                elapsedAllUs, resAll.size(), elapsedGenreUs, resGenre.size());

        assertEquals(300, resAll.size());
        assertEquals(150, resGenre.size());
        assertTrue(elapsedGenreUs < 50_000, "El doble filtrado en RAM debe completarse en menos de 50 ms");
    }

    /**
     * CP-CB-05 (Utilización de Recursos):
     * Evalúa estabilidad temporal de MovieController.decrementMovieStock() durante 30 decrementos sucesivos.
     */
    @Test
    @Order(4)
    @DisplayName("CP-CB-05: Estabilidad de I/O en MovieController.decrementMovieStock()")
    void testDecrementMovieStockRepeatedIO() {
        CatalogService catalogService = new CatalogService();
        catalogService.catalog.clear();
        catalogService.catalog.add(buildSampleMovie("tt_perf_01", "Perf Movie", "Action", "50"));

        BuyerController buyerController = new BuyerController(
                "admin@test.com", "1234", catalogService, new RestTemplateBuilder()
        );
        MovieController movieController = new MovieController(
                "http://localhost", "dummy_key", buyerController, catalogService
        );

        long startNs = System.nanoTime();
        for (int i = 0; i < 30; i++) {
            EndpointResponse res = movieController.decrementMovieStock("tt_perf_01", 1);
            assertFalse(res.error, "El decremento debe ser exitoso mientras haya stock");
        }
        long totalMs = (System.nanoTime() - startNs) / 1_000_000;

        Movie updated = catalogService.getMovieById("tt_perf_01");
        System.out.printf("[CP-CB-05] 30 escrituras completas en %d ms | Stock final=%s%n", totalMs, updated.stock);

        assertEquals("20", updated.stock);
        assertTrue(totalMs < 5000, "30 ciclos de persistencia JSON no deben superar 5 segundos");
    }

    /**
     * CP-CB-01 (Comportamiento Temporal - Ramas de validación previa en BuyerController.rent):
     * Verifica detección temprana de carrito vacío / stock cero sin disparar llamadas HTTP internas.
     */
    @Test
    @Order(5)
    @DisplayName("CP-CB-01: Cortocircuito temporal en BuyerController.rent() ante stock 0")
    void testBuyerControllerRentFastFailBranch() {
        CatalogService catalogService = new CatalogService();
        catalogService.catalog.clear();
        catalogService.catalog.add(buildSampleMovie("tt_zero", "Zero Stock Movie", "Action", "0"));

        BuyerController buyerController = new BuyerController(
                "admin@test.com", "1234", catalogService, new RestTemplateBuilder()
        );

        // Registrar comprador de prueba
        buyerController.addBuyer("Test User", "test_cb01@ucab.edu.ve", "pass123", "Caracas", "04140000000");
        Buyer created = buyerController.users.users.stream()
                .filter(b -> "test_cb01@ucab.edu.ve".equals(b.email))
                .findFirst()
                .orElseThrow();

        buyerController.addToCart(created.id, "tt_zero", "2026-12-01", "2026-12-05", "10", "4");

        long startNs = System.nanoTime();
        EndpointResponse res = buyerController.rent(created.id);
        long elapsedMs = (System.nanoTime() - startNs) / 1_000_000;

        System.out.printf("[CP-CB-01] Rechazo preventivo por stock=0 en %d ms -> %s%n", elapsedMs, res.message);
        assertTrue(res.error);
        assertEquals("Una o más películas del carrito no están disponibles", res.message);
        assertTrue(elapsedMs < 100, "La validación previa debe abortar en menos de 100 ms sin llamada RestTemplate");
    }
}
