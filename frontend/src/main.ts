import {createApp} from 'vue'
import {createPinia} from 'pinia'
import {createRouter,createWebHashHistory} from 'vue-router'
import {VueQueryPlugin,QueryClient} from '@tanstack/vue-query'
import './style.css'
import App from './App.vue'
import {routes} from './routes'
import {installBrowserLog} from './studio/browser-log'

const router=createRouter({
  history:createWebHashHistory(),
  scrollBehavior:()=>({top:0}),
  routes
})
const queryClient = new QueryClient({defaultOptions:{queries:{retry:1,staleTime:3000}}})
const app=createApp(App)
const disconnect=installBrowserLog(app,router)
app.onUnmount(disconnect)
app.use(createPinia()).use(router).use(VueQueryPlugin,{queryClient}).mount('#app')
