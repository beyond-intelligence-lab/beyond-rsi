"""What a daemon does, a family of its methods at a time, as a program of the SDK asks for it.

A :class:`hmz.sdk.client.Client` makes any call there is (`client.call("chat.list",
{...})`), and what it is answered is whatever JSON the daemon said. A family is the same
calls with names and types: `client.chats.list(workspace=...)`. There is one family for each
group of methods in `prot/daemon/openrpc.json`, each in a module of its own here and reached
as an attribute of the client, and between them they cover every method a daemon serves --
which is what makes anything the web page does something a program can do.

A family holds nothing but its client: it is made when first asked for and costs one object.
"""

from hmz.sessions.family import Family, Subscription

__all__ = ["Family", "Subscription"]
