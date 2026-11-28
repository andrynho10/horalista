import Link from "next/link";

const NEGOCIOS = [
  {
    slug: "barberia-don-pepe",
    nombre: "Barbería Don Pepe",
    detalle: "Barbería en Providencia",
    admin: "donpepe",
  },
  { slug: "kine-andes", nombre: "Kine Andes", detalle: "Kinesiología en Ñuñoa", admin: "kineandes" },
];

export default function Inicio() {
  return (
    <main className="mx-auto max-w-2xl px-4 py-12">
      <h1 className="text-3xl font-semibold">HoraLista</h1>
      <p className="mt-2 text-slate-600">
        Asistente de reservas por chat para negocios pequeños. Proyecto de portafolio: los
        negocios, personas y teléfonos son ficticios.
      </p>

      <h2 className="mt-10 text-lg font-medium">Prueba el chat como cliente</h2>
      <ul className="mt-3 grid gap-3 sm:grid-cols-2">
        {NEGOCIOS.map((n) => (
          <li key={n.slug}>
            <Link
              href={`/chat/${n.slug}`}
              className="block rounded-xl border border-slate-200 bg-white p-4 shadow-sm hover:border-marca"
            >
              <span className="font-medium">{n.nombre}</span>
              <span className="block text-sm text-slate-500">{n.detalle}</span>
            </Link>
          </li>
        ))}
      </ul>

      <h2 className="mt-10 text-lg font-medium">Panel del negocio</h2>
      <p className="mt-2 text-sm text-slate-600">
        <Link href="/admin/login" className="text-marca underline">
          Entrar al panel
        </Link>{" "}
        con <code>donpepe</code> o <code>kineandes</code>, contraseña de demo{" "}
        <code>demo1234</code>.
      </p>
    </main>
  );
}
