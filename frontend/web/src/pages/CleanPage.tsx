import { useSearchParams } from "react-router-dom";
import { EmbedFrame } from "../components/EmbedFrame";

/**
 * Раздел «Чистка сканов»: существующая студия ретуши (LaMa) внутри общей
 * оболочки. Параметр `project` открывает конкретную главу библиотеки.
 */
export function CleanPage() {
  const [searchParams] = useSearchParams();
  const query = searchParams.toString();
  const src = query ? `/clean/studio/?${query}` : "/clean/studio/";
  return (
    <EmbedFrame
      title="Чистка сканов"
      subtitle="Студия ретуши: маска кистью и удаление водяных знаков LaMa"
      src={src}
    />
  );
}
