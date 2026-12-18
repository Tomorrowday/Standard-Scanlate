/** @type {import('next').NextConfig} */
const nextConfig = {
  // Статический экспорт: единый backend отдаёт редактор с /translator-ui,
  // поэтому в продакшене не нужен отдельный Node/Next-процесс.
  output: "export",
  basePath: "/translator-ui",
  trailingSlash: true,
  images: {
    unoptimized: true,
  },
};

export default nextConfig;
