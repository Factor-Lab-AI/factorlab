import type { RouteRecordRaw } from 'vue-router'
import Home from './Home.vue'

export const routes: RouteRecordRaw[] = [
  { path: '/', component: Home },
  { path: '/research', component: () => import('./research/Page.vue') },
  { path: '/research/compose', component: () => import('./layers/ComposePage.vue') },
  { path: '/books', component: () => import('./books/Page.vue') },
  { path: '/books/compose', component: () => import('./layers/ComposePage.vue') },
  { path: '/data', component: () => import('./Catalog.vue') },
  { path: '/data/produce', component: () => import('./production/ProductionPage.vue') },
  { path: '/settings', component: () => import('./Settings.vue') },
  { path: '/records', component: () => import('./Records.vue') },
  { path: '/help', component: () => import('./studio/HelpContent.vue') },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]
