import { useSearchParams } from "react-router-dom";
import { EmbedFrame } from "../components/EmbedFrame";

/**
 * Раздел «Перевод»: встроенный редактор переводчика.
 *
 * Параметры адреса `title`, `chapter`, `page` пробрасываются в iframe и
 * открывают нужную главу/страницу без ручного поиска в дереве проекта.
 */
export function TranslatorPage() {
  const [searchParams] = useSearchParams();
  const query = searchParams.toString();
  const src = query ? `/translator-ui/?${query}` : "/translator-ui/";
  return (
    <EmbedFrame
      title="Перевод"
      subtitle="Редактор перевода: детекция баблов, OCR, клин, перевод и вёрстка"
      src={src}
    />
  );
}
