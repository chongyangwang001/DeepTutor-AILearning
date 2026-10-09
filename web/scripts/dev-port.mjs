import net from "node:net";

// A connect-only check misses Windows excluded port ranges (EACCES).
export function probePort(port, host) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen({ port, host, exclusive: true }, () => {
      const actual = server.address().port;
      server.close((error) => error ? reject(error) : resolve(actual));
    });
  });
}

export async function resolvePort(preferred, host, { probe = probePort, attempts = 1000, strict = false } = {}) {
  if (!Number.isInteger(preferred) || preferred < 0 || preferred > 65535) {
    throw new Error("端口必须是 0～65535 之间的整数");
  }
  let lastError;
  for (let port = preferred; port <= Math.min(65535, preferred + attempts - 1); port++) {
    try {
      return await probe(port, host);
    } catch (error) {
      if (!["EACCES", "EADDRINUSE"].includes(error.code)) throw error;
      lastError = error;
      if (strict) break;
    }
  }
  throw new Error(`无法绑定前端端口 ${preferred}（${lastError?.code}）。请使用 --port 指定其他端口。`);
}

export function parseDevArgs(args, defaultPort = "3782") {
  let port = defaultPort;
  let host; // Match Next's default unspecified host (dual stack where supported).
  const forwarded = [];
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (["--port", "-p", "--hostname", "-H"].includes(arg)) {
      const value = args[++i];
      if (!value || value.startsWith("-")) throw new Error(`${arg} 缺少参数`);
      if (["--port", "-p"].includes(arg)) port = value;
      else host = value;
    } else if (/^(--port|-p)=/.test(arg)) {
      port = arg.slice(arg.indexOf("=") + 1);
    } else if (/^(--hostname|-H)=/.test(arg)) {
      host = arg.slice(arg.indexOf("=") + 1);
    } else {
      forwarded.push(arg);
    }
  }
  if (!/^\d+$/.test(String(port))) throw new Error("端口必须是整数");
  return { port: Number(port), host, forwarded };
}
