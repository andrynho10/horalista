import { Chat } from "@/components/chat";

export default async function PaginaChat({ params }: { params: Promise<{ negocio: string }> }) {
  const { negocio } = await params;
  return <Chat slug={negocio} />;
}
