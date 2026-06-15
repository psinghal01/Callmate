import { NextRequest, NextResponse } from 'next/server'

function backendBaseUrl(): string {
  return (
    process.env.INTERNAL_API_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    'http://localhost:8000'
  ).replace(/\/+$/, '')
}

async function proxy(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params
  const target = new URL(`${backendBaseUrl()}/api/${path.map(encodeURIComponent).join('/')}`)
  target.search = request.nextUrl.search

  const headers = new Headers()
  const contentType = request.headers.get('content-type')
  if (contentType) headers.set('content-type', contentType)

  const apiKey = process.env.INTERNAL_API_KEY?.trim()
  if (apiKey) headers.set('X-API-Key', apiKey)

  const hasBody = request.method !== 'GET' && request.method !== 'HEAD'
  const body = hasBody ? await request.arrayBuffer() : undefined

  try {
    const res = await fetch(target.toString(), {
      method: request.method,
      headers,
      body,
      cache: 'no-store',
    })
    const resBody = await res.arrayBuffer()
    const resHeaders = new Headers()
    const resType = res.headers.get('content-type')
    if (resType) resHeaders.set('content-type', resType)
    return new NextResponse(resBody, { status: res.status, headers: resHeaders })
  } catch {
    return NextResponse.json({ detail: 'Could not reach backend.' }, { status: 502 })
  }
}

export const GET = proxy
export const POST = proxy
export const PUT = proxy
export const PATCH = proxy
export const DELETE = proxy
