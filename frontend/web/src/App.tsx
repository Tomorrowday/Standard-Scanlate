import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { EmptyState, ToastProvider } from "./components/ui";
import { CleanPage } from "./pages/CleanPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DiscoveryPage } from "./pages/DiscoveryPage";
import { JobsPage } from "./pages/JobsPage";
import { LibraryPage } from "./pages/LibraryPage";
import { ReviewPage } from "./pages/ReviewPage";
import { SeriesDetailPage } from "./pages/SeriesDetailPage";
import { SeriesListPage } from "./pages/SeriesListPage";
import { SettingsPage } from "./pages/SettingsPage";
import { StitchPage } from "./pages/StitchPage";
import { TranslatorPage } from "./pages/TranslatorPage";
import { UpscalePage } from "./pages/UpscalePage";
import { VolumeSplitPage } from "./pages/VolumeSplitPage";
import { VolumesPage } from "./pages/VolumesPage";

function NotFoundPage() {
  return (
    <div className="page">
      <div className="card">
        <EmptyState
          icon="search"
          title="Страница не найдена"
          text="Возможно, ссылка устарела или тайтл был удалён."
          action={
            <Link to="/" className="btn btn-primary">
              На главную
            </Link>
          }
        />
      </div>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<DashboardPage />} />
            <Route path="series" element={<SeriesListPage />} />
            <Route path="series/:id" element={<SeriesDetailPage />} />
            <Route path="discover" element={<DiscoveryPage />} />
            <Route path="jobs" element={<JobsPage />} />
            <Route path="library" element={<LibraryPage />} />
            <Route path="volumes" element={<VolumesPage />} />
            <Route path="volumes/:id" element={<VolumeSplitPage />} />
            <Route path="clean" element={<CleanPage />} />
            <Route path="translation" element={<TranslatorPage />} />
            <Route path="upscale" element={<UpscalePage />} />
            <Route path="stitch" element={<StitchPage />} />
            <Route path="review" element={<ReviewPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </ToastProvider>
    </BrowserRouter>
  );
}
